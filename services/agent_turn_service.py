import json
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from database.connection import SessionLocal
from database.models import AgentTurn, Conversation
from database.tenant_session import tenant_session, require_user_id
from repositories.agent_turn_repository import AgentTurnRepository
from repositories.conversation_repository import ConversationRepository
from services.conversation_service import ConversationService

class ConversationNotFoundError(Exception): pass
class ActiveAgentTurnError(Exception): pass
class AgentTurnNotFoundError(Exception): pass
class InvalidAgentTurnStateError(Exception): pass


class AgentTurnRetryNotReadyError(Exception):
    def __init__(self, retry_after_at: datetime):
        self.retry_after_at = retry_after_at
        super().__init__(f"This agent turn cannot be retried before {retry_after_at.isoformat()}.")


class AgentTurnService:
    ACTIVE_STATUSES = ("running", "waiting_for_approval", "ready", "waiting_for_retry")

    def __init__(self, session_factory: sessionmaker = SessionLocal):
        self.session_factory = session_factory

    @staticmethod
    def _validate_execution_state(execution_state: dict[str, Any]) -> None:
        if not isinstance(execution_state, dict):
            raise ValueError("Execution state must be a dictionary.")
        try:
            json.dumps(execution_state, allow_nan=False)
        except (TypeError, ValueError) as exc:
            raise ValueError("Execution state must contain JSON-serializable values.") from exc

    @staticmethod
    def _serialize_turn(turn: AgentTurn) -> dict[str, Any]:
        return {
            "id": str(turn.id), "conversation_id": str(turn.conversation_id),
            "status": turn.status, "execution_state": turn.execution_state,
            "retry_after_at": turn.retry_after_at,
            "created_at": turn.created_at.isoformat(),
            "updated_at": turn.updated_at.isoformat(),
        }

    @staticmethod
    def _validate_retry_deadline(value: datetime | None) -> None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("retry_after_at must be timezone-aware.")

    def save_checkpoint(self, turn_id: UUID, messages: list[dict[str, Any]],
                        message_keys: list[str], execution_state: dict[str, Any],
                        user_id: UUID | None = None) -> dict[str, Any] | None:
        user_id = require_user_id(user_id)
        self._validate_execution_state(execution_state)
        if not isinstance(messages, list) or not isinstance(message_keys, list):
            raise ValueError("Messages and message_keys must be lists.")
        if len(messages) != len(message_keys) or not messages:
            raise ValueError("Messages and message_keys must have equal non-zero lengths.")
        if any(not isinstance(k, str) or not k.strip() or len(k) > 255 for k in message_keys):
            raise ValueError("Every message key must be a non-empty string of at most 255 characters.")
        if len(set(message_keys)) != len(message_keys):
            raise ValueError("Message keys must be unique within a checkpoint.")
        normalized = []
        for message in messages:
            if not isinstance(message, dict):
                raise ValueError("Every message must be a dictionary.")
            try: normalized.append(json.loads(json.dumps(message, allow_nan=False)))
            except (TypeError, ValueError) as exc:
                raise ValueError("Messages must contain JSON-serializable values.") from exc

        with tenant_session(self.session_factory, user_id) as session:
            turn = AgentTurnRepository.get_by_id_for_update(session, turn_id, user_id=user_id)
            if turn is None: return None
            if turn.status != "running":
                raise InvalidAgentTurnStateError(f"Cannot checkpoint a {turn.status} turn. Only running turns can be checkpointed.")
            
            persisted = []
            for message, key in zip(normalized, message_keys):
                ConversationService.update_title_from_first_message(
                    session=session,
                    conversation_id=turn.conversation_id,
                    user_id=user_id,
                    message=message,
                )
                saved = ConversationRepository.add_message(
                    session=session,
                    user_id=user_id,
                    conversation_id=turn.conversation_id,
                    message_data=message,
                    agent_turn_id=turn.id,
                    message_key=key,
                )
                persisted.append(str(saved.id))

            if not AgentTurnRepository.update_execution_state(session, turn.id, execution_state, user_id=user_id):
                raise InvalidAgentTurnStateError("Could not update the agent execution state.")
            session.refresh(turn)
            return {"turn": self._serialize_turn(turn), "persisted_message_ids": persisted, "message_keys": message_keys}

    def create_turn(self, conversation_id: UUID, execution_state: dict[str, Any],
                    user_id: UUID | None = None) -> dict[str, Any]:
        user_id = require_user_id(user_id)
        self._validate_execution_state(execution_state)
        with tenant_session(self.session_factory, user_id) as session:
            conversation = session.scalar(select(Conversation).where(
                Conversation.id == conversation_id, Conversation.user_id == user_id).with_for_update())
            if conversation is None:
                raise ConversationNotFoundError("Conversation does not exist.")
            active = AgentTurnRepository.get_active_by_conversation(session, conversation_id, user_id=user_id)
            if active is not None:
                raise ActiveAgentTurnError("This conversation already has an active agent turn.")
            turn = AgentTurnRepository.create(session, conversation_id, execution_state, user_id=user_id)
            return self._serialize_turn(turn)

    def get_turn(self, turn_id: UUID, user_id: UUID | None = None) -> dict[str, Any] | None:
        user_id = require_user_id(user_id)
        with tenant_session(self.session_factory, user_id) as session:
            turn = AgentTurnRepository.get_by_id(session, turn_id, user_id=user_id)
            return self._serialize_turn(turn) if turn else None

    def get_active_turn(self, conversation_id: UUID, user_id: UUID | None = None) -> dict[str, Any] | None:
        user_id = require_user_id(user_id)
        with tenant_session(self.session_factory, user_id) as session:
            turn = AgentTurnRepository.get_active_by_conversation(session, conversation_id, user_id=user_id)
            return self._serialize_turn(turn) if turn else None

    def save_execution_state(self, turn_id: UUID, execution_state: dict[str, Any],
                             user_id: UUID | None = None) -> bool:
        user_id = require_user_id(user_id)
        self._validate_execution_state(execution_state)
        with tenant_session(self.session_factory, user_id) as session:
            turn = AgentTurnRepository.get_by_id_for_update(session, turn_id, user_id=user_id)
            if turn is None: return False
            if turn.status not in self.ACTIVE_STATUSES:
                raise InvalidAgentTurnStateError(f"Cannot update execution state for a {turn.status} turn.")
            return AgentTurnRepository.update_execution_state(session, turn_id, execution_state, user_id=user_id)

    def _transition(self, user_id: UUID, turn_id: UUID, expected: str, new: str,
                    retry_after_at: datetime | None = None) -> bool:
        with tenant_session(self.session_factory, user_id) as session:
            turn = AgentTurnRepository.get_by_id_for_update(session, turn_id, user_id=user_id)
            if turn is None: return False
            if turn.status != expected:
                raise InvalidAgentTurnStateError(f"Cannot transition turn from {turn.status} to {new}.")
            return AgentTurnRepository.transition_status(session, turn_id, expected, new, retry_after_at, user_id=user_id)

    def resume_turn(self, turn_id: UUID, user_id: UUID | None = None) -> bool:
        return self._transition(require_user_id(user_id), turn_id, "ready", "running")

    def pause_for_retry(self, turn_id: UUID, retry_after_at: datetime | None = None,
                        user_id: UUID | None = None) -> bool:
        self._validate_retry_deadline(retry_after_at)
        return self._transition(require_user_id(user_id), turn_id, "running", "waiting_for_retry", retry_after_at)

    def resume_after_retry(self, turn_id: UUID, user_id: UUID | None = None) -> bool:
        user_id = require_user_id(user_id)
        with tenant_session(self.session_factory, user_id) as session:
            turn = AgentTurnRepository.get_by_id_for_update(session, turn_id, user_id=user_id)
            if turn is None: return False
            if turn.status != "waiting_for_retry":
                raise InvalidAgentTurnStateError("Only a waiting_for_retry turn can be retried.")
            now = datetime.now(timezone.utc)
            if turn.retry_after_at is not None and now < turn.retry_after_at:
                raise AgentTurnRetryNotReadyError(turn.retry_after_at)
            return AgentTurnRepository.transition_status(session, turn_id, "waiting_for_retry", "running", user_id=user_id)

    def complete_turn(self, turn_id: UUID, user_id: UUID | None = None) -> bool:
        return self._transition(require_user_id(user_id), turn_id, "running", "completed")

    def fail_turn(self, turn_id: UUID, user_id: UUID | None = None) -> bool:
        return self._transition(require_user_id(user_id), turn_id, "running", "failed")


agent_turn_service = AgentTurnService()
