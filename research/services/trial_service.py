
import json
from datetime import datetime, timezone
from typing import Any, Callable
from uuid import UUID

from sqlalchemy.orm import Session

from database.connection import SessionLocal
from research.models import ResearchTrial
from research.repositories.experiment_repository import (
    ResearchExperimentRepository,
)
from research.repositories.trial_repository import (
    ResearchTrialRepository,
)


class ResearchTrialService:
    """Application service for benchmark trial management."""

    STATUSES = frozenset({
        "pending",
        "running",
        "completed",
        "failed",
        "skipped",
    })

    TRANSITIONS = {
        "pending": {"running", "failed", "skipped"},
        "running": {"completed", "failed", "skipped"},
        "completed": set(),
        "failed": set(),
        "skipped": set(),
    }

    def __init__(
        self,
        session_factory: Callable[[], Session] = SessionLocal,
    ):
        self.session_factory = session_factory

    @staticmethod
    def _validate_json_dict(
        value: dict[str, Any] | None,
        field_name: str,
    ) -> dict[str, Any] | None:
        if value is None:
            return None

        if not isinstance(value, dict):
            raise ValueError(f"{field_name} must be a dictionary.")

        try:
            return json.loads(json.dumps(value))
        except (TypeError, ValueError) as error:
            raise ValueError(
                f"{field_name} cannot be stored as JSON."
            ) from error

    @staticmethod
    def _serialize(trial: ResearchTrial) -> dict[str, Any]:
        return {
            "id": str(trial.id),
            "experiment_id": str(trial.experiment_id),
            "benchmark_case_id": trial.benchmark_case_id,
            "trial_number": trial.trial_number,
            "status": trial.status,
            "expected_outcome": trial.expected_outcome,
            "actual_outcome": trial.actual_outcome,
            "evidence": trial.evidence,
            "duration_ms": trial.duration_ms,
            "started_at": (
                trial.started_at.isoformat()
                if trial.started_at else None
            ),
            "completed_at": (
                trial.completed_at.isoformat()
                if trial.completed_at else None
            ),
            "created_at": trial.created_at.isoformat(),
        }

    def create_trial(
        self,
        experiment_id: UUID,
        benchmark_case_id: str,
        trial_number: int,
        expected_outcome: dict[str, Any] | None = None,
    ) -> dict[str, Any]:

        if not isinstance(experiment_id, UUID):
            raise ValueError("experiment_id must be a UUID.")

        if (
            not isinstance(benchmark_case_id, str)
            or not benchmark_case_id.strip()
        ):
            raise ValueError(
                "benchmark_case_id must be a non-empty string."
            )

        if len(benchmark_case_id.strip()) > 128:
            raise ValueError(
                "benchmark_case_id must not exceed 128 characters."
            )

        if isinstance(trial_number, bool) or not isinstance(
            trial_number, int
        ):
            raise ValueError("trial_number must be an integer.")

        if trial_number < 1:
            raise ValueError("trial_number must be at least 1.")

        expected_outcome = self._validate_json_dict(
            expected_outcome,
            "expected_outcome",
        )

        with self.session_factory() as session:
            with session.begin():
                experiment = ResearchExperimentRepository.get_by_id(
                    session,
                    experiment_id,
                )

                if experiment is None:
                    raise ValueError("Research experiment not found.")

                if experiment.status != "pending":
                    raise ValueError(
                        "Trials can only be added to pending experiments."
                    )

                trial = ResearchTrialRepository.create(
                    session=session,
                    experiment_id=experiment_id,
                    benchmark_case_id=benchmark_case_id.strip(),
                    trial_number=trial_number,
                    expected_outcome=expected_outcome,
                )

                result = self._serialize(trial)

            return result

    def get_trial(
        self,
        trial_id: UUID,
    ) -> dict[str, Any] | None:
        if not isinstance(trial_id, UUID):
            raise ValueError("trial_id must be a UUID.")

        with self.session_factory() as session:
            trial = ResearchTrialRepository.get_by_id(
                session,
                trial_id,
            )

            return self._serialize(trial) if trial else None

    def list_trials(
        self,
        experiment_id: UUID,
        limit: int = 100,
        offset: int = 0,
    ) -> dict[str, Any]:
        if not isinstance(experiment_id, UUID):
            raise ValueError("experiment_id must be a UUID.")

        self._validate_pagination(limit, offset)

        with self.session_factory() as session:
            trials, total = ResearchTrialRepository.list_by_experiment(
                session,
                experiment_id,
                limit,
                offset,
            )

            return {
                "trials": [self._serialize(item) for item in trials],
                "total": total,
                "limit": limit,
                "offset": offset,
            }

    def start_trial(self, trial_id: UUID) -> dict[str, Any]:
        return self._update_trial(
            trial_id=trial_id,
            new_status="running",
        )

    def finish_trial(
        self,
        trial_id: UUID,
        status: str,
        actual_outcome: dict[str, Any] | None = None,
        evidence: dict[str, Any] | None = None,
        duration_ms: int | None = None,
    ) -> dict[str, Any]:
        if status not in {"completed", "failed", "skipped"}:
            raise ValueError(
                "Final trial status must be completed, failed, or skipped."
            )

        actual_outcome = self._validate_json_dict(
            actual_outcome,
            "actual_outcome",
        )
        evidence = self._validate_json_dict(
            evidence,
            "evidence",
        )

        if duration_ms is not None:
            if isinstance(duration_ms, bool) or not isinstance(
                duration_ms, int
            ):
                raise ValueError("duration_ms must be an integer.")

            if duration_ms < 0:
                raise ValueError("duration_ms must be zero or greater.")

        return self._update_trial(
            trial_id=trial_id,
            new_status=status,
            actual_outcome=actual_outcome,
            evidence=evidence,
            duration_ms=duration_ms,
        )

    def _update_trial(
        self,
        trial_id: UUID,
        new_status: str,
        actual_outcome: dict[str, Any] | None = None,
        evidence: dict[str, Any] | None = None,
        duration_ms: int | None = None,
    ) -> dict[str, Any]:
        if not isinstance(trial_id, UUID):
            raise ValueError("trial_id must be a UUID.")

        now = datetime.now(timezone.utc)

        with self.session_factory() as session:
            with session.begin():
                trial = ResearchTrialRepository.get_by_id(
                    session,
                    trial_id,
                )

                if trial is None:
                    raise ValueError("Research trial not found.")

                if new_status not in self.TRANSITIONS.get(
                    trial.status, set()
                ):
                    raise ValueError(
                        f"Invalid trial status transition: "
                        f"{trial.status} -> {new_status}."
                    )

                trial = ResearchTrialRepository.update_result(
                    session=session,
                    trial=trial,
                    status=new_status,
                    actual_outcome=actual_outcome,
                    evidence=evidence,
                    duration_ms=duration_ms,
                    started_at=(
                        now if new_status == "running" else None
                    ),
                    completed_at=(
                        now if new_status in {
                            "completed", "failed", "skipped"
                        } else None
                    ),
                )

                result = self._serialize(trial)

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
