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


class ResearchTrial(Base):
    __tablename__ = "research_trials"

    __table_args__ = (
        CheckConstraint(
            "status IN "
            "('pending', 'running', 'completed', 'failed', 'skipped')",
            name="ck_research_trials_status",
        ),
        CheckConstraint(
            "trial_number > 0",
            name="ck_research_trials_trial_number_positive",
        ),
        CheckConstraint(
            "duration_ms IS NULL OR duration_ms >= 0",
            name="ck_research_trials_duration_nonnegative",
        ),
        UniqueConstraint(
            "experiment_id",
            "benchmark_case_id",
            "trial_number",
            name="uq_research_trials_experiment_case_number",
        ),
        Index(
            "ix_research_trials_experiment_status",
            "experiment_id",
            "status",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PostgreSQLUUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )

    experiment_id: Mapped[UUID] = mapped_column(
        PostgreSQLUUID(as_uuid=True),
        ForeignKey(
            "research_experiments.id",
            name="fk_research_trials_experiment_id",
            ondelete="CASCADE",
        ),
        nullable=False,
    )

    benchmark_case_id: Mapped[str] = mapped_column(
        String(128),
        nullable=False,
    )

    trial_number: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        server_default=text("'pending'"),
    )

    expected_outcome: Mapped[dict | None] = mapped_column(
        JSONB,
        nullable=True,
    )

    actual_outcome: Mapped[dict | None] = mapped_column(
        JSONB,
        nullable=True,
    )

    evidence: Mapped[dict] = mapped_column(
        JSONB,
        nullable=False,
        server_default=text("'{}'::jsonb"),
    )

    duration_ms: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )

    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )