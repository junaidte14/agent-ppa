
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from research.models import ResearchEvent


class ResearchEventRepository:
    """Persistence operations for research execution events.

    Events are append-only. The caller owns the transaction.
    """

    @staticmethod
    def create(
        session: Session,
        event_id: UUID,
        experiment_id: UUID,
        event_type: str,
        trial_id: UUID | None = None,
        event_status: str | None = None,
        tool_name: str | None = None,
        event_data: dict[str, Any] | None = None,
        duration_ms: int | None = None,
    ) -> tuple[ResearchEvent, bool]:
        statement = (
            insert(ResearchEvent)
            .values(
                event_id=event_id,
                experiment_id=experiment_id,
                trial_id=trial_id,
                event_type=event_type,
                event_status=event_status,
                tool_name=tool_name,
                event_data=event_data or {},
                duration_ms=duration_ms,
            )
            .on_conflict_do_nothing(
                index_elements=[ResearchEvent.event_id]
            )
            .returning(ResearchEvent.id)
        )

        inserted_id = session.scalar(statement)

        if inserted_id is not None:
            event = session.get(ResearchEvent, inserted_id)

            if event is None:
                raise RuntimeError(
                    "Inserted research event could not be retrieved."
                )

            return event, True

        existing_event = ResearchEventRepository.get_by_event_id(
            session,
            event_id,
        )

        if existing_event is None:
            raise RuntimeError(
                "Research event conflict occurred, but the existing "
                "event could not be retrieved."
            )

        return existing_event, False

    @staticmethod
    def get_by_event_id(
        session: Session,
        event_id: UUID,
    ) -> ResearchEvent | None:
        statement = select(ResearchEvent).where(
            ResearchEvent.event_id == event_id
        )

        return session.scalar(statement)

    @staticmethod
    def list_by_experiment(
        session: Session,
        experiment_id: UUID,
        limit: int = 100,
        offset: int = 0,
    ) -> tuple[list[ResearchEvent], int]:
        filters = ResearchEvent.experiment_id == experiment_id

        total = session.scalar(
            select(func.count())
            .select_from(ResearchEvent)
            .where(filters)
        ) or 0

        statement = (
            select(ResearchEvent)
            .where(filters)
            .order_by(
                ResearchEvent.created_at.asc(),
                ResearchEvent.id.asc(),
            )
            .limit(limit)
            .offset(offset)
        )

        events = list(session.scalars(statement).all())

        return events, total

    @staticmethod
    def list_by_trial(
        session: Session,
        trial_id: UUID,
        limit: int = 100,
        offset: int = 0,
    ) -> tuple[list[ResearchEvent], int]:
        filters = ResearchEvent.trial_id == trial_id

        total = session.scalar(
            select(func.count())
            .select_from(ResearchEvent)
            .where(filters)
        ) or 0

        statement = (
            select(ResearchEvent)
            .where(filters)
            .order_by(
                ResearchEvent.created_at.asc(),
                ResearchEvent.id.asc(),
            )
            .limit(limit)
            .offset(offset)
        )

        events = list(session.scalars(statement).all())

        return events, total
