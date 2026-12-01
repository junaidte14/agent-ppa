
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from research.models import ResearchTrial


class ResearchTrialRepository:
    """Persistence operations for individual research trials."""

    @staticmethod
    def create(
        session: Session,
        experiment_id: UUID,
        benchmark_case_id: str,
        trial_number: int,
        expected_outcome: dict[str, Any] | None = None,
    ) -> ResearchTrial:
        trial = ResearchTrial(
            experiment_id=experiment_id,
            benchmark_case_id=benchmark_case_id,
            trial_number=trial_number,
            expected_outcome=expected_outcome,
        )

        session.add(trial)
        session.flush()

        return trial

    @staticmethod
    def get_by_id(
        session: Session,
        trial_id: UUID,
    ) -> ResearchTrial | None:
        return session.get(ResearchTrial, trial_id)

    @staticmethod
    def list_by_experiment(
        session: Session,
        experiment_id: UUID,
        limit: int = 100,
        offset: int = 0,
    ) -> tuple[list[ResearchTrial], int]:
        filters = ResearchTrial.experiment_id == experiment_id

        total = session.scalar(
            select(func.count())
            .select_from(ResearchTrial)
            .where(filters)
        ) or 0

        statement = (
            select(ResearchTrial)
            .where(filters)
            .order_by(
                ResearchTrial.benchmark_case_id.asc(),
                ResearchTrial.trial_number.asc(),
            )
            .limit(limit)
            .offset(offset)
        )

        trials = list(session.scalars(statement).all())

        return trials, total

    @staticmethod
    def update_result(
        session: Session,
        trial: ResearchTrial,
        status: str,
        actual_outcome: dict[str, Any] | None = None,
        evidence: dict[str, Any] | None = None,
        duration_ms: int | None = None,
        started_at=None,
        completed_at=None,
    ) -> ResearchTrial:
        trial.status = status
        trial.actual_outcome = actual_outcome

        if evidence is not None:
            trial.evidence = evidence

        if duration_ms is not None:
            trial.duration_ms = duration_ms

        if started_at is not None:
            trial.started_at = started_at

        if completed_at is not None:
            trial.completed_at = completed_at

        session.flush()

        return trial
