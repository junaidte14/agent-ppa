
import json
from typing import Any, Callable
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from database.connection import SessionLocal
from repositories.agent_event_repository import AgentEventRepository


class AgentEventService:
    """
    Application service for agent execution events.

    Owns database sessions and transaction boundaries.
    Delegates database operations to AgentEventRepository.

    Events are append-only. This service provides no update
    or delete operations.
    """

    EVENT_TYPES = frozenset({
        "turn_started",
        "llm_request_started",
        "llm_response_received",
        "tool_call_proposed",
        "tool_call_validated",
        "tool_call_rejected",
        "tool_execution_started",
        "tool_execution_completed",
        "tool_execution_failed",
        "approval_requested",
        "approval_approved",
        "approval_rejected",
        "retry_scheduled",
        "retry_started",
        "recovery_started",
        "recovery_completed",
        "turn_completed",
        "turn_failed",
    })

    def __init__(
        self,
        session_factory: Callable[[], Session] = SessionLocal,
    ):
        self.session_factory = session_factory

    @classmethod
    def _validate_event_type(cls, event_type: str) -> str:
        if not isinstance(event_type, str):
            raise ValueError("event_type must be a string.")

        event_type = event_type.strip()

        if event_type not in cls.EVENT_TYPES:
            raise ValueError(
                f"Unsupported event type: {event_type}."
            )

        return event_type

    @staticmethod
    def _validate_optional_uuid(
        value: UUID | None,
        field_name: str,
    ) -> None:
        if value is not None and not isinstance(value, UUID):
            raise ValueError(f"{field_name} must be a UUID or None.")

    @staticmethod
    def _validate_optional_string(
        value: str | None,
        field_name: str,
        max_length: int,
    ) -> str | None:
        if value is None:
            return None

        if not isinstance(value, str):
            raise ValueError(f"{field_name} must be a string or None.")

        value = value.strip()

        if not value:
            raise ValueError(f"{field_name} must not be empty.")

        if len(value) > max_length:
            raise ValueError(
                f"{field_name} must not exceed {max_length} characters."
            )

        return value

    @staticmethod
    def _validate_event_data(
        event_data: dict[str, Any] | None,
    ) -> dict[str, Any]:
        if event_data is None:
            return {}

        if not isinstance(event_data, dict):
            raise ValueError("event_data must be a dictionary.")

        try:
            # Ensure the data can be stored as PostgreSQL JSONB.
            normalized = json.loads(json.dumps(event_data))
        except (TypeError, ValueError) as error:
            raise ValueError(
                "event_data contains data that cannot be stored as JSON."
            ) from error

        return normalized

    @staticmethod
    def _validate_duration(duration_ms: int | None) -> None:
        if duration_ms is None:
            return

        if isinstance(duration_ms, bool) or not isinstance(duration_ms, int):
            raise ValueError("duration_ms must be an integer or None.")

        if duration_ms < 0:
            raise ValueError("duration_ms must be zero or greater.")

    @staticmethod
    def _validate_pagination(
        limit: int,
        offset: int,
    ) -> None:
        if isinstance(limit, bool) or not isinstance(limit, int):
            raise ValueError("limit must be an integer.")

        if isinstance(offset, bool) or not isinstance(offset, int):
            raise ValueError("offset must be an integer.")

        if not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100.")

        if offset < 0:
            raise ValueError("offset must be zero or greater.")

    @staticmethod
    def _serialize(event) -> dict[str, Any]:
        return {
            "id": str(event.id),
            "event_id": str(event.event_id),
            "agent_turn_id": (
                str(event.agent_turn_id)
                if event.agent_turn_id is not None
                else None
            ),
            "conversation_id": (
                str(event.conversation_id)
                if event.conversation_id is not None
                else None
            ),
            "event_type": event.event_type,
            "event_status": event.event_status,
            "tool_name": event.tool_name,
            "tool_call_id": event.tool_call_id,
            "event_data": event.event_data,
            "duration_ms": event.duration_ms,
            "created_at": event.created_at.isoformat(),
        }

    def record_event(
        self,
        event_type: str,
        agent_turn_id: UUID | None = None,
        conversation_id: UUID | None = None,
        event_status: str | None = None,
        tool_name: str | None = None,
        tool_call_id: str | None = None,
        event_data: dict[str, Any] | None = None,
        duration_ms: int | None = None,
        event_id: UUID | None = None,
    ) -> dict[str, Any]:

        event_type = self._validate_event_type(event_type)

        self._validate_optional_uuid(
            agent_turn_id,
            "agent_turn_id",
        )
        self._validate_optional_uuid(
            conversation_id,
            "conversation_id",
        )
        self._validate_optional_uuid(event_id, "event_id")

        event_status = self._validate_optional_string(
            event_status,
            "event_status",
            32,
        )
        tool_name = self._validate_optional_string(
            tool_name,
            "tool_name",
            255,
        )
        tool_call_id = self._validate_optional_string(
            tool_call_id,
            "tool_call_id",
            255,
        )

        event_data = self._validate_event_data(event_data)
        self._validate_duration(duration_ms)

        # Generate a stable identifier for this recording attempt.
        event_id = event_id or uuid4()

        with self.session_factory() as session:
            with session.begin():
                event, created = AgentEventRepository.create(
                    session=session,
                    event_id=event_id,
                    event_type=event_type,
                    agent_turn_id=agent_turn_id,
                    conversation_id=conversation_id,
                    event_status=event_status,
                    tool_name=tool_name,
                    tool_call_id=tool_call_id,
                    event_data=event_data,
                    duration_ms=duration_ms,
                )

                result = self._serialize(event)
                result["created"] = created

            return result

    def list_recent_events(
        self,
        limit: int = 100,
        offset: int = 0,
    ) -> dict[str, Any]:
        self._validate_pagination(limit, offset)

        with self.session_factory() as session:
            events, total = AgentEventRepository.list_recent(
                session=session,
                limit=limit,
                offset=offset,
            )

            return {
                "events": [
                    self._serialize(event)
                    for event in events
                ],
                "total": total,
                "limit": limit,
                "offset": offset,
            }

    def list_turn_events(
        self,
        agent_turn_id: UUID,
        limit: int = 100,
        offset: int = 0,
    ) -> dict[str, Any]:
        self._validate_optional_uuid(agent_turn_id, "agent_turn_id")
        if agent_turn_id is None:
            raise ValueError("agent_turn_id is required.")

        self._validate_pagination(limit, offset)

        with self.session_factory() as session:
            events, total = AgentEventRepository.list_by_turn(
                session=session,
                agent_turn_id=agent_turn_id,
                limit=limit,
                offset=offset,
            )

            return {
                "events": [
                    self._serialize(event)
                    for event in events
                ],
                "total": total,
                "limit": limit,
                "offset": offset,
            }

    def list_conversation_events(
        self,
        conversation_id: UUID,
        limit: int = 100,
        offset: int = 0,
    ) -> dict[str, Any]:
        self._validate_optional_uuid(
            conversation_id,
            "conversation_id",
        )
        if conversation_id is None:
            raise ValueError("conversation_id is required.")

        self._validate_pagination(limit, offset)

        with self.session_factory() as session:
            events, total = AgentEventRepository.list_by_conversation(
                session=session,
                conversation_id=conversation_id,
                limit=limit,
                offset=offset,
            )

            return {
                "events": [
                    self._serialize(event)
                    for event in events
                ],
                "total": total,
                "limit": limit,
                "offset": offset,
            }


agent_event_service = AgentEventService()
