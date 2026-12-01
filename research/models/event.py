from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID as PostgreSQLUUID
from sqlalchemy.orm import Mapped, mapped_column

from database.base import Base


class ResearchEvent(Base):
    __tablename__ = "research_events"

    __table_args__ = (
        UniqueConstraint(
            "event_id",
            name="uq_research_events_event_id",
        ),
        CheckConstraint(
            "duration_ms IS NULL OR duration_ms >= 0",
            name="ck_research_events_duration_nonnegative",
        ),
        Index(
            "ix_research_events_experiment_created_at",
            "experiment_id",
            "created_at",
        ),
        Index(
            "ix_research_events_trial_created_at",
            "trial_id",
            "created_at",
        ),
        Index(
            "ix_research_events_type_created_at",
            "event_type",
            "created_at",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PostgreSQLUUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )

    event_id: Mapped[UUID] = mapped_column(
        PostgreSQLUUID(as_uuid=True),
        nullable=False,
    )

    experiment_id: Mapped[UUID] = mapped_column(
        PostgreSQLUUID(as_uuid=True),
        ForeignKey(
            "research_experiments.id",
            name="fk_research_events_experiment_id",
            ondelete="CASCADE",
        ),
        nullable=False,
    )

    trial_id: Mapped[UUID | None] = mapped_column(
        PostgreSQLUUID(as_uuid=True),
        ForeignKey(
            "research_trials.id",
            name="fk_research_events_trial_id",
            ondelete="CASCADE",
        ),
        nullable=True,
    )

    event_type: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
    )

    event_status: Mapped[str | None] = mapped_column(
        String(32),
        nullable=True,
    )

    tool_name: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
    )

    event_data: Mapped[dict] = mapped_column(
        JSONB,
        nullable=False,
        server_default=text("'{}'::jsonb"),
    )

    duration_ms: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )