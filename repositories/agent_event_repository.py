from typing import Any
from uuid import UUID
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session
from database.models import AgentEvent, AgentTurn, Conversation
from database.tenant_session import require_user_id


class AgentEventRepository:
    """Data access for events with explicit owner filters."""

    @staticmethod
    def create(session: Session, user_id: UUID, event_id: UUID, event_type: str,
               agent_turn_id: UUID | None = None, conversation_id: UUID | None = None,
               event_status: str | None = None, tool_name: str | None = None,
               tool_call_id: str | None = None, event_data: dict[str, Any] | None = None,
               duration_ms: int | None = None) -> tuple[AgentEvent, bool]:
        user_id = require_user_id(user_id)
        # Do not permit a tenant-owned event to reference another
        # tenant's turn or conversation through otherwise-valid FKs.
        if agent_turn_id is not None:
            turn = session.scalar(select(AgentTurn.id).where(
                AgentTurn.id == agent_turn_id, AgentTurn.user_id == user_id))
            if turn is None:
                raise ValueError("Agent turn not found for the authenticated user.")
        if conversation_id is not None:
            conversation = session.scalar(select(Conversation.id).where(
                Conversation.id == conversation_id, Conversation.user_id == user_id))
            if conversation is None:
                raise ValueError("Conversation not found for the authenticated user.")
        if agent_turn_id is not None and conversation_id is not None:
            matching = session.scalar(select(AgentTurn.id).where(
                AgentTurn.id == agent_turn_id, AgentTurn.user_id == user_id,
                AgentTurn.conversation_id == conversation_id))
            if matching is None:
                raise ValueError("Event turn and conversation do not belong together.")

        stmt = insert(AgentEvent).values(
            user_id=user_id, event_id=event_id, agent_turn_id=agent_turn_id,
            conversation_id=conversation_id, event_type=event_type,
            event_status=event_status, tool_name=tool_name, tool_call_id=tool_call_id,
            event_data=event_data or {}, duration_ms=duration_ms
        ).on_conflict_do_nothing(index_elements=[AgentEvent.event_id]).returning(AgentEvent.id)
        inserted_id = session.scalar(stmt)
        if inserted_id is not None:
            event = session.get(AgentEvent, inserted_id)
            if event is None: raise RuntimeError("Inserted agent event could not be retrieved.")
            return event, True
        existing = AgentEventRepository.get_by_event_id(session, user_id, event_id)
        if existing is None:
            raise RuntimeError("Event ID conflict belongs to another tenant or could not be retrieved.")
        return existing, False

    @staticmethod
    def get_by_event_id(session: Session, user_id: UUID, event_id: UUID) -> AgentEvent | None:
        user_id = require_user_id(user_id)
        return session.scalar(select(AgentEvent).where(
            AgentEvent.user_id == user_id, AgentEvent.event_id == event_id))

    @staticmethod
    def _list(session: Session, user_id: UUID, filters: tuple, order, limit: int, offset: int):
        user_id = require_user_id(user_id)
        where = (AgentEvent.user_id == user_id, *filters)
        total = session.scalar(select(func.count()).select_from(AgentEvent).where(*where)) or 0
        events = list(session.scalars(select(AgentEvent).where(*where).order_by(*order).limit(limit).offset(offset)).all())
        return events, total

    @staticmethod
    def list_recent(session: Session, user_id: UUID, limit: int = 100, offset: int = 0):
        return AgentEventRepository._list(session, user_id, (),
            (AgentEvent.created_at.desc(), AgentEvent.id.desc()), limit, offset)

    @staticmethod
    def list_by_turn(session: Session, user_id: UUID, agent_turn_id: UUID,
                     limit: int = 100, offset: int = 0):
        return AgentEventRepository._list(session, user_id,
            (AgentEvent.agent_turn_id == agent_turn_id,),
            (AgentEvent.created_at.asc(), AgentEvent.id.asc()), limit, offset)

    @staticmethod
    def list_by_conversation(session: Session, user_id: UUID, conversation_id: UUID,
                             limit: int = 100, offset: int = 0):
        return AgentEventRepository._list(session, user_id,
            (AgentEvent.conversation_id == conversation_id,),
            (AgentEvent.created_at.asc(), AgentEvent.id.asc()), limit, offset)
