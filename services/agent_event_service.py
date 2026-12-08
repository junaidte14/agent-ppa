import json
from typing import Any, Callable
from uuid import UUID, uuid4
from sqlalchemy.orm import Session
from database.connection import SessionLocal
from database.tenant_session import tenant_session, require_user_id
from repositories.agent_event_repository import AgentEventRepository


class AgentEventService:
    EVENT_TYPES = frozenset({
        "turn_started", "llm_request_started", "llm_response_received",
        "tool_call_proposed", "tool_call_validated", "tool_call_rejected",
        "tool_execution_started", "tool_execution_completed", "tool_execution_failed",
        "approval_requested", "approval_approved", "approval_rejected",
        "retry_scheduled", "retry_started", "recovery_started", "recovery_completed",
        "turn_completed", "turn_failed",
    })

    def __init__(self, session_factory: Callable[[], Session] = SessionLocal):
        self.session_factory = session_factory

    @classmethod
    def _validate_event_type(cls, value: str) -> str:
        if not isinstance(value, str) or value.strip() not in cls.EVENT_TYPES:
            raise ValueError(f"Unsupported event type: {value}.")
        return value.strip()

    @staticmethod
    def _validate_pagination(limit: int, offset: int) -> None:
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100.")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            raise ValueError("offset must be zero or greater.")

    @staticmethod
    def _serialize(event) -> dict[str, Any]:
        return {
            "id": str(event.id), "event_id": str(event.event_id),
            "agent_turn_id": str(event.agent_turn_id) if event.agent_turn_id else None,
            "conversation_id": str(event.conversation_id) if event.conversation_id else None,
            "event_type": event.event_type, "event_status": event.event_status,
            "tool_name": event.tool_name, "tool_call_id": event.tool_call_id,
            "event_data": event.event_data, "duration_ms": event.duration_ms,
            "created_at": event.created_at.isoformat(),
        }

    def record_event(self, event_type: str, agent_turn_id: UUID | None = None,
                     conversation_id: UUID | None = None, event_status: str | None = None,
                     tool_name: str | None = None, tool_call_id: str | None = None,
                     event_data: dict[str, Any] | None = None, duration_ms: int | None = None,
                     event_id: UUID | None = None, user_id: UUID | None = None) -> dict[str, Any]:
        user_id = require_user_id(user_id)
        event_type = self._validate_event_type(event_type)
        for value, field in ((agent_turn_id, "agent_turn_id"), (conversation_id, "conversation_id"), (event_id, "event_id")):
            if value is not None and not isinstance(value, UUID):
                raise ValueError(f"{field} must be a UUID or None.")
        for value, field, max_len in ((event_status, "event_status", 32), (tool_name, "tool_name", 255), (tool_call_id, "tool_call_id", 255)):
            if value is not None and (not isinstance(value, str) or not value.strip() or len(value.strip()) > max_len):
                raise ValueError(f"{field} must be a non-empty string of at most {max_len} characters.")
        if event_data is None: event_data = {}
        if not isinstance(event_data, dict): raise ValueError("event_data must be a dictionary.")
        try: event_data = json.loads(json.dumps(event_data))
        except (TypeError, ValueError) as exc: raise ValueError("event_data contains data that cannot be stored as JSON.") from exc
        if duration_ms is not None and (isinstance(duration_ms, bool) or not isinstance(duration_ms, int) or duration_ms < 0):
            raise ValueError("duration_ms must be a non-negative integer or None.")
        with tenant_session(self.session_factory, user_id) as session:
            event, created = AgentEventRepository.create(
                session, user_id, event_id or uuid4(), event_type, agent_turn_id,
                conversation_id, event_status.strip() if event_status else None,
                tool_name.strip() if tool_name else None, tool_call_id.strip() if tool_call_id else None,
                event_data, duration_ms)
            result = self._serialize(event)
            result["created"] = created
            return result

    def _list(self, method: str, key: UUID | None, user_id: UUID | None,
              limit: int, offset: int) -> dict[str, Any]:
        user_id = require_user_id(user_id)
        self._validate_pagination(limit, offset)
        with tenant_session(self.session_factory, user_id) as session:
            if method == "recent":
                events, total = AgentEventRepository.list_recent(session, user_id, limit, offset)
            elif method == "turn":
                events, total = AgentEventRepository.list_by_turn(session, user_id, key, limit, offset)
            else:
                events, total = AgentEventRepository.list_by_conversation(session, user_id, key, limit, offset)
            return {"events": [self._serialize(e) for e in events], "total": total,
                    "limit": limit, "offset": offset}

    def list_recent_events(self, limit: int = 100, offset: int = 0, user_id: UUID | None = None):
        return self._list("recent", None, user_id, limit, offset)

    def list_turn_events(self, agent_turn_id: UUID, limit: int = 100, offset: int = 0,
                         user_id: UUID | None = None):
        if not isinstance(agent_turn_id, UUID): raise ValueError("agent_turn_id is required.")
        return self._list("turn", agent_turn_id, user_id, limit, offset)

    def list_conversation_events(self, conversation_id: UUID, limit: int = 100, offset: int = 0,
                                 user_id: UUID | None = None):
        if not isinstance(conversation_id, UUID): raise ValueError("conversation_id is required.")
        return self._list("conversation", conversation_id, user_id, limit, offset)


agent_event_service = AgentEventService()
