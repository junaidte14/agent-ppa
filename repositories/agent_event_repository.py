
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from database.models import AgentEvent


class AgentEventRepository:
    """
    PostgreSQL data-access layer for agent execution events.

    The caller owns the SQLAlchemy session and transaction.
    This repository never commits, rolls back, or closes sessions.
    """

    @staticmethod
    def create(
        session: Session,
        event_id: UUID,
        event_type: str,
        agent_turn_id: UUID | None = None,
        conversation_id: UUID | None = None,
        event_status: str | None = None,
        tool_name: str | None = None,
        tool_call_id: str | None = None,
        event_data: dict[str, Any] | None = None,
        duration_ms: int | None = None,
    ) -> tuple[AgentEvent, bool]:
        """
        Insert an event.

        Returns:
            (event, created)

            created=True means a new event was inserted.
            created=False means this event_id already existed.
        """

        statement = (
            insert(AgentEvent)
            .values(
                event_id=event_id,
                agent_turn_id=agent_turn_id,
                conversation_id=conversation_id,
                event_type=event_type,
                event_status=event_status,
                tool_name=tool_name,
                tool_call_id=tool_call_id,
                event_data=event_data or {},
                duration_ms=duration_ms,
            )
            .on_conflict_do_nothing(
                index_elements=[AgentEvent.event_id]
            )
            .returning(AgentEvent.id)
        )

        inserted_id = session.scalar(statement)

        if inserted_id is not None:
            event = session.get(AgentEvent, inserted_id)

            if event is None:
                raise RuntimeError(
                    "Inserted agent event could not be retrieved."
                )

            return event, True

        # The event_id already exists. Return the existing event
        # rather than creating a duplicate.
        existing_event = AgentEventRepository.get_by_event_id(
            session,
            event_id,
        )

        if existing_event is None:
            raise RuntimeError(
                "Agent event conflict occurred, but the existing "
                "event could not be retrieved."
            )

        return existing_event, False

    @staticmethod
    def get_by_event_id(
        session: Session,
        event_id: UUID,
    ) -> AgentEvent | None:
        statement = select(AgentEvent).where(
            AgentEvent.event_id == event_id
        )

        return session.scalar(statement)

    @staticmethod
    def list_recent(
        session: Session,
        limit: int = 100,
        offset: int = 0,
    ) -> tuple[list[AgentEvent], int]:
        """
        List the latest events across all conversations and turns.

        Newest events appear first.
        """
        count_statement = (
            select(func.count())
            .select_from(AgentEvent)
        )

        total = session.scalar(count_statement) or 0

        statement = (
            select(AgentEvent)
            .order_by(
                AgentEvent.created_at.desc(),
                AgentEvent.id.desc(),
            )
            .limit(limit)
            .offset(offset)
        )

        events = list(session.scalars(statement).all())

        return events, total

    @staticmethod
    def list_by_turn(
        session: Session,
        agent_turn_id: UUID,
        limit: int = 100,
        offset: int = 0,
    ) -> tuple[list[AgentEvent], int]:
        count_statement = (
            select(func.count())
            .select_from(AgentEvent)
            .where(AgentEvent.agent_turn_id == agent_turn_id)
        )

        total = session.scalar(count_statement) or 0

        statement = (
            select(AgentEvent)
            .where(AgentEvent.agent_turn_id == agent_turn_id)
            .order_by(
                AgentEvent.created_at.asc(),
                AgentEvent.id.asc(),
            )
            .limit(limit)
            .offset(offset)
        )

        events = list(session.scalars(statement).all())

        return events, total

    @staticmethod
    def list_by_conversation(
        session: Session,
        conversation_id: UUID,
        limit: int = 100,
        offset: int = 0,
    ) -> tuple[list[AgentEvent], int]:
        count_statement = (
            select(func.count())
            .select_from(AgentEvent)
            .where(AgentEvent.conversation_id == conversation_id)
        )

        total = session.scalar(count_statement) or 0

        statement = (
            select(AgentEvent)
            .where(AgentEvent.conversation_id == conversation_id)
            .order_by(
                AgentEvent.created_at.asc(),
                AgentEvent.id.asc(),
            )
            .limit(limit)
            .offset(offset)
        )

        events = list(session.scalars(statement).all())

        return events, total
