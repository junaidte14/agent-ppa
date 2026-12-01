
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from research.models import ResearchExperiment


class ResearchExperimentRepository:
    """Persistence operations for research experiments.

    The caller owns the session and transaction.
    """

    @staticmethod
    def create(
        session: Session,
        name: str,
        profile_name: str,
        benchmark_name: str,
        benchmark_version: str,
        repetitions: int,
        config_snapshot: dict[str, Any],
        provider: str | None = None,
        model_name: str | None = None,
        git_commit: str | None = None,
        system_prompt_hash: str | None = None,
    ) -> ResearchExperiment:
        experiment = ResearchExperiment(
            name=name,
            profile_name=profile_name,
            benchmark_name=benchmark_name,
            benchmark_version=benchmark_version,
            repetitions=repetitions,
            config_snapshot=config_snapshot,
            provider=provider,
            model_name=model_name,
            git_commit=git_commit,
            system_prompt_hash=system_prompt_hash,
        )

        session.add(experiment)
        session.flush()

        return experiment

    @staticmethod
    def get_by_id(
        session: Session,
        experiment_id: UUID,
    ) -> ResearchExperiment | None:
        return session.get(ResearchExperiment, experiment_id)

    @staticmethod
    def list_recent(
        session: Session,
        limit: int = 100,
        offset: int = 0,
    ) -> tuple[list[ResearchExperiment], int]:
        total = session.scalar(
            select(func.count()).select_from(ResearchExperiment)
        ) or 0

        statement = (
            select(ResearchExperiment)
            .order_by(
                ResearchExperiment.created_at.desc(),
                ResearchExperiment.id.desc(),
            )
            .limit(limit)
            .offset(offset)
        )

        experiments = list(session.scalars(statement).all())

        return experiments, total

    @staticmethod
    def update_status(
        session: Session,
        experiment: ResearchExperiment,
        status: str,
        started_at=None,
        completed_at=None,
    ) -> ResearchExperiment:
        experiment.status = status

        if started_at is not None:
            experiment.started_at = started_at

        if completed_at is not None:
            experiment.completed_at = completed_at

        session.flush()

        return experiment
