import json
from datetime import datetime, timezone
from typing import Any, Callable
from uuid import UUID

from sqlalchemy.orm import Session

from database.connection import SessionLocal
from research.config.profiles import get_profile
from research.models import ResearchExperiment
from research.repositories.experiment_repository import (
    ResearchExperimentRepository,
)


class ResearchExperimentService:
    """Application service for research experiment management."""

    STATUSES = frozenset({
        "pending",
        "running",
        "completed",
        "failed",
        "cancelled",
    })

    TRANSITIONS = {
        "pending": {"running", "failed", "cancelled"},
        "running": {"completed", "failed", "cancelled"},
        "completed": set(),
        "failed": set(),
        "cancelled": set(),
    }

    def __init__(
        self,
        session_factory: Callable[[], Session] = SessionLocal,
    ):
        self.session_factory = session_factory

    @staticmethod
    def _validate_string(
        value: str,
        field_name: str,
        max_length: int,
    ) -> str:
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{field_name} must be a non-empty string.")

        value = value.strip()

        if len(value) > max_length:
            raise ValueError(
                f"{field_name} must not exceed {max_length} characters."
            )

        return value

    @staticmethod
    def _validate_json_dict(
        value: dict[str, Any],
        field_name: str,
    ) -> dict[str, Any]:
        if not isinstance(value, dict):
            raise ValueError(f"{field_name} must be a dictionary.")

        try:
            return json.loads(json.dumps(value))
        except (TypeError, ValueError) as error:
            raise ValueError(
                f"{field_name} cannot be stored as JSON."
            ) from error

    @staticmethod
    def _serialize(experiment: ResearchExperiment) -> dict[str, Any]:
        return {
            "id": str(experiment.id),
            "name": experiment.name,
            "profile_name": experiment.profile_name,
            "benchmark_name": experiment.benchmark_name,
            "benchmark_version": experiment.benchmark_version,
            "provider": experiment.provider,
            "model_name": experiment.model_name,
            "repetitions": experiment.repetitions,
            "config_snapshot": experiment.config_snapshot,
            "git_commit": experiment.git_commit,
            "system_prompt_hash": experiment.system_prompt_hash,
            "status": experiment.status,
            "created_at": experiment.created_at.isoformat(),
            "started_at": (
                experiment.started_at.isoformat()
                if experiment.started_at else None
            ),
            "completed_at": (
                experiment.completed_at.isoformat()
                if experiment.completed_at else None
            ),
        }

    def create_experiment(
        self,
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
    ) -> dict[str, Any]:

        name = self._validate_string(name, "name", 255)
        profile_name = self._validate_string(
            profile_name, "profile_name", 64
        ).lower()
        benchmark_name = self._validate_string(
            benchmark_name, "benchmark_name", 128
        )
        benchmark_version = self._validate_string(
            benchmark_version, "benchmark_version", 64
        )

        # Reject unknown profile names before persisting the experiment.
        profile = get_profile(profile_name)

        if isinstance(repetitions, bool) or not isinstance(
            repetitions, int
        ):
            raise ValueError("repetitions must be an integer.")

        if repetitions < 1:
            raise ValueError("repetitions must be at least 1.")

        config_snapshot = self._validate_json_dict(
            config_snapshot,
            "config_snapshot",
        )

        optional_fields = {
            "provider": provider,
            "model_name": model_name,
            "git_commit": git_commit,
            "system_prompt_hash": system_prompt_hash,
        }

        optional_limits = {
            "provider": 128,
            "model_name": 255,
            "git_commit": 64,
            "system_prompt_hash": 128,
        }

        for field_name, value in optional_fields.items():
            if value is not None:
                optional_fields[field_name] = self._validate_string(
                    value,
                    field_name,
                    optional_limits[field_name],
                )

        # Store the resolved profile flags as part of the experiment
        # configuration so the experiment remains reproducible.
        config_snapshot["profile"] = {
            "name": profile.name,
            "authorization": profile.authorization,
            "human_approval": profile.human_approval,
            "idempotency": profile.idempotency,
            "retry": profile.retry,
            "recovery": profile.recovery,
            "conflict_detection": profile.conflict_detection,
        }

        with self.session_factory() as session:
            with session.begin():
                experiment = ResearchExperimentRepository.create(
                    session=session,
                    name=name,
                    profile_name=profile_name,
                    benchmark_name=benchmark_name,
                    benchmark_version=benchmark_version,
                    repetitions=repetitions,
                    config_snapshot=config_snapshot,
                    provider=optional_fields["provider"],
                    model_name=optional_fields["model_name"],
                    git_commit=optional_fields["git_commit"],
                    system_prompt_hash=optional_fields[
                        "system_prompt_hash"
                    ],
                )

                result = self._serialize(experiment)

            return result

    def get_experiment(
        self,
        experiment_id: UUID,
    ) -> dict[str, Any] | None:
        if not isinstance(experiment_id, UUID):
            raise ValueError("experiment_id must be a UUID.")

        with self.session_factory() as session:
            experiment = ResearchExperimentRepository.get_by_id(
                session,
                experiment_id,
            )

            return (
                self._serialize(experiment)
                if experiment is not None else None
            )

    def list_experiments(
        self,
        limit: int = 100,
        offset: int = 0,
    ) -> dict[str, Any]:
        self._validate_pagination(limit, offset)

        with self.session_factory() as session:
            experiments, total = (
                ResearchExperimentRepository.list_recent(
                    session,
                    limit,
                    offset,
                )
            )

            return {
                "experiments": [
                    self._serialize(item) for item in experiments
                ],
                "total": total,
                "limit": limit,
                "offset": offset,
            }

    def update_status(
        self,
        experiment_id: UUID,
        new_status: str,
    ) -> dict[str, Any]:
        if not isinstance(experiment_id, UUID):
            raise ValueError("experiment_id must be a UUID.")

        if new_status not in self.STATUSES:
            raise ValueError(f"Unsupported experiment status: {new_status}")

        now = datetime.now(timezone.utc)

        with self.session_factory() as session:
            with session.begin():
                experiment = ResearchExperimentRepository.get_by_id(
                    session,
                    experiment_id,
                )

                if experiment is None:
                    raise ValueError("Research experiment not found.")

                allowed = self.TRANSITIONS[experiment.status]

                if new_status not in allowed:
                    raise ValueError(
                        f"Invalid experiment status transition: "
                        f"{experiment.status} -> {new_status}."
                    )

                experiment = ResearchExperimentRepository.update_status(
                    session=session,
                    experiment=experiment,
                    status=new_status,
                    started_at=(
                        now if new_status == "running" else None
                    ),
                    completed_at=(
                        now if new_status in {
                            "completed", "failed", "cancelled"
                        } else None
                    ),
                )

                result = self._serialize(experiment)

            return result

    @staticmethod
    def _validate_pagination(limit: int, offset: int) -> None:
        if isinstance(limit, bool) or not isinstance(limit, int):
            raise ValueError("limit must be an integer.")

        if isinstance(offset, bool) or not isinstance(offset, int):
            raise ValueError("offset must be an integer.")

        if not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100.")

        if offset < 0:
            raise ValueError("offset must be zero or greater.")
