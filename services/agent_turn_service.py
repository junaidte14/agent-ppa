import json
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from database.connection import SessionLocal
from database.models import AgentTurn, Conversation
from repositories.agent_turn_repository import AgentTurnRepository
from repositories.conversation_repository import ConversationRepository


class ConversationNotFoundError(Exception):
    pass


class ActiveAgentTurnError(Exception):
    pass


class AgentTurnNotFoundError(Exception):
    pass


class InvalidAgentTurnStateError(Exception):
    pass


class AgentTurnRetryNotReadyError(Exception):
    def __init__(self, retry_after_at: datetime):
        self.retry_after_at = retry_after_at
        super().__init__(
            f"This agent turn cannot be retried before "
            f"{retry_after_at.isoformat()}."
        )


class AgentTurnService:

    ACTIVE_STATUSES = (
        "running",
        "waiting_for_approval",
        "ready",
        "waiting_for_retry",
    )

    def __init__(
        self,
        session_factory: sessionmaker = SessionLocal,
    ):
        self.session_factory = session_factory

    @staticmethod
    def _validate_execution_state(
        execution_state: dict[str, Any],
    ) -> None:
        if not isinstance(execution_state, dict):
            raise ValueError("Execution state must be a dictionary.")

        try:
            json.dumps(execution_state, allow_nan=False)
        except (TypeError, ValueError) as exc:
            raise ValueError(
                "Execution state must contain JSON-serializable values."
            ) from exc

    @staticmethod
    def _serialize_turn(turn: AgentTurn) -> dict[str, Any]:
        return {
            "id": str(turn.id),
            "conversation_id": str(turn.conversation_id),
            "status": turn.status,
            "execution_state": turn.execution_state,
            "retry_after_at": turn.retry_after_at,
            "created_at": turn.created_at.isoformat(),
            "updated_at": turn.updated_at.isoformat(),
        }

    @staticmethod
    def _validate_retry_deadline(
        retry_after_at: datetime | None,
    ) -> None:
        if retry_after_at is not None:
            if (
                retry_after_at.tzinfo is None
                or retry_after_at.utcoffset() is None
            ):
                raise ValueError(
                    "retry_after_at must be timezone-aware."
                )

    def save_checkpoint(
        self,
        turn_id: UUID,
        messages: list[dict[str, Any]],
        message_keys: list[str],
        execution_state: dict[str, Any],
    ) -> dict[str, Any] | None:
        self._validate_execution_state(execution_state)

        if not isinstance(messages, list):
            raise ValueError("Messages must be a list.")

        if not isinstance(message_keys, list):
            raise ValueError("Message keys must be a list.")

        if len(messages) != len(message_keys):
            raise ValueError(
                "The number of messages must match the number of message keys."
            )

        if not messages:
            raise ValueError("At least one message is required.")

        if any(
            not isinstance(key, str)
            or not key.strip()
            or len(key) > 255
            for key in message_keys
        ):
            raise ValueError(
                "Every message key must be a non-empty string "
                "of at most 255 characters."
            )

        if len(set(message_keys)) != len(message_keys):
            raise ValueError("Message keys must be unique within a checkpoint.")

        normalized_messages = []

        for message in messages:
            if not isinstance(message, dict):
                raise ValueError("Every message must be a dictionary.")

            try:
                normalized = json.loads(
                    json.dumps(message, allow_nan=False)
                )
            except (TypeError, ValueError) as exc:
                raise ValueError(
                    "Messages must contain JSON-serializable values."
                ) from exc

            normalized_messages.append(normalized)

        with self.session_factory() as session:
            with session.begin():
                turn = AgentTurnRepository.get_by_id_for_update(
                    session,
                    turn_id,
                )

                if turn is None:
                    return None

                if turn.status != "running":
                    raise InvalidAgentTurnStateError(
                        f"Cannot checkpoint a {turn.status} turn. "
                        "Only running turns can be checkpointed."
                    )

                persisted_message_ids = []

                for message, message_key in zip(
                    normalized_messages,
                    message_keys,
                ):
                    saved_message = ConversationRepository.add_message(
                        session=session,
                        conversation_id=turn.conversation_id,
                        message_data=message,
                        agent_turn_id=turn.id,
                        message_key=message_key,
                    )

                    persisted_message_ids.append(
                        str(saved_message.id)
                    )

                updated = AgentTurnRepository.update_execution_state(
                    session=session,
                    turn_id=turn.id,
                    execution_state=execution_state,
                )

                if not updated:
                    raise InvalidAgentTurnStateError(
                        "Could not update the agent execution state."
                    )

                session.refresh(turn)

                return {
                    "turn": self._serialize_turn(turn),
                    "persisted_message_ids": persisted_message_ids,
                    "message_keys": message_keys,
                }

    def create_turn(
        self,
        conversation_id: UUID,
        execution_state: dict[str, Any],
    ) -> dict[str, Any]:
        self._validate_execution_state(execution_state)

        with self.session_factory() as session:
            with session.begin():
                conversation = session.scalar(
                    select(Conversation)
                    .where(Conversation.id == conversation_id)
                    .with_for_update()
                )

                if conversation is None:
                    raise ConversationNotFoundError(
                        "Conversation does not exist."
                    )

                active_turn = (
                    AgentTurnRepository.get_active_by_conversation(
                        session,
                        conversation_id,
                    )
                )

                if active_turn is not None:
                    raise ActiveAgentTurnError(
                        "This conversation already has an active agent turn."
                    )

                turn = AgentTurnRepository.create(
                    session=session,
                    conversation_id=conversation_id,
                    execution_state=execution_state,
                )

                return self._serialize_turn(turn)

    def get_turn(
        self,
        turn_id: UUID,
    ) -> dict[str, Any] | None:
        with self.session_factory() as session:
            turn = AgentTurnRepository.get_by_id(
                session,
                turn_id,
            )

            if turn is None:
                return None

            return self._serialize_turn(turn)

    def get_active_turn(
        self,
        conversation_id: UUID,
    ) -> dict[str, Any] | None:
        with self.session_factory() as session:
            turn = AgentTurnRepository.get_active_by_conversation(
                session,
                conversation_id,
            )

            if turn is None:
                return None

            return self._serialize_turn(turn)

    def save_execution_state(
        self,
        turn_id: UUID,
        execution_state: dict[str, Any],
    ) -> bool:
        self._validate_execution_state(execution_state)

        with self.session_factory() as session:
            with session.begin():
                turn = AgentTurnRepository.get_by_id_for_update(
                    session,
                    turn_id,
                )

                if turn is None:
                    return False

                if turn.status not in self.ACTIVE_STATUSES:
                    raise InvalidAgentTurnStateError(
                        f"Cannot update execution state for a "
                        f"{turn.status} turn."
                    )

                return AgentTurnRepository.update_execution_state(
                    session,
                    turn_id,
                    execution_state,
                )

    def resume_turn(
        self,
        turn_id: UUID,
    ) -> bool:
        with self.session_factory() as session:
            with session.begin():
                turn = AgentTurnRepository.get_by_id_for_update(
                    session,
                    turn_id,
                )

                if turn is None:
                    return False

                if turn.status != "ready":
                    raise InvalidAgentTurnStateError(
                        "Only a ready turn can be resumed."
                    )

                return AgentTurnRepository.transition_status(
                    session,
                    turn_id,
                    expected_status="ready",
                    new_status="running",
                )

    def pause_for_retry(
        self,
        turn_id: UUID,
        retry_after_at: datetime | None = None,
    ) -> bool:
        self._validate_retry_deadline(retry_after_at)

        with self.session_factory() as session:
            with session.begin():
                turn = AgentTurnRepository.get_by_id_for_update(
                    session,
                    turn_id,
                )

                if turn is None:
                    return False

                if turn.status != "running":
                    raise InvalidAgentTurnStateError(
                        f"Cannot pause a {turn.status} turn for retry. "
                        "Only running turns can be paused."
                    )

                return AgentTurnRepository.transition_status(
                    session=session,
                    turn_id=turn_id,
                    expected_status="running",
                    new_status="waiting_for_retry",
                    retry_after_at=retry_after_at,
                )

    def resume_after_retry(
        self,
        turn_id: UUID,
    ) -> bool:
        with self.session_factory() as session:
            with session.begin():
                turn = AgentTurnRepository.get_by_id_for_update(
                    session,
                    turn_id,
                )

                if turn is None:
                    return False

                if turn.status != "waiting_for_retry":
                    raise InvalidAgentTurnStateError(
                        "Only a waiting_for_retry turn can be retried."
                    )

                now = datetime.now(timezone.utc)

                if (
                    turn.retry_after_at is not None
                    and now < turn.retry_after_at
                ):
                    raise AgentTurnRetryNotReadyError(
                        turn.retry_after_at
                    )

                return AgentTurnRepository.transition_status(
                    session=session,
                    turn_id=turn_id,
                    expected_status="waiting_for_retry",
                    new_status="running",
                )

    def complete_turn(
        self,
        turn_id: UUID,
    ) -> bool:
        return self._finish_turn(
            turn_id,
            expected_status="running",
            new_status="completed",
        )

    def fail_turn(
        self,
        turn_id: UUID,
    ) -> bool:
        return self._finish_turn(
            turn_id,
            expected_status="running",
            new_status="failed",
        )

    def _finish_turn(
        self,
        turn_id: UUID,
        expected_status: str,
        new_status: str,
    ) -> bool:
        with self.session_factory() as session:
            with session.begin():
                turn = AgentTurnRepository.get_by_id_for_update(
                    session,
                    turn_id,
                )

                if turn is None:
                    return False

                if turn.status != expected_status:
                    raise InvalidAgentTurnStateError(
                        f"Cannot transition turn from {turn.status} "
                        f"to {new_status}."
                    )

                return AgentTurnRepository.transition_status(
                    session,
                    turn_id,
                    expected_status=expected_status,
                    new_status=new_status,
                )


agent_turn_service = AgentTurnService()