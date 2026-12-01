from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Index,
    Integer,
    String,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID as PostgreSQLUUID
from sqlalchemy.orm import Mapped, mapped_column

from database.base import Base


class ResearchExperiment(Base):
    __tablename__ = "research_experiments"

    __table_args__ = (
        CheckConstraint(
            "status IN "
            "('pending', 'running', 'completed', 'failed', 'cancelled')",
            name="ck_research_experiments_status",
        ),
        CheckConstraint(
            "repetitions > 0",
            name="ck_research_experiments_repetitions_positive",
        ),
        Index(
            "ix_research_experiments_status_created_at",
            "status",
            "created_at",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PostgreSQLUUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )

    name: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    profile_name: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
    )

    benchmark_name: Mapped[str] = mapped_column(
        String(128),
        nullable=False,
    )

    benchmark_version: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
    )

    provider: Mapped[str | None] = mapped_column(
        String(128),
        nullable=True,
    )

    model_name: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
    )

    repetitions: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    # Complete, reproducible experiment configuration.
    config_snapshot: Mapped[dict] = mapped_column(
        JSONB,
        nullable=False,
    )

    # Source-control revision used for this experiment.
    git_commit: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
    )

    # Version or hash identifying the system prompt.
    system_prompt_hash: Mapped[str | None] = mapped_column(
        String(128),
        nullable=True,
    )

    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        server_default=text("'pending'"),
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )