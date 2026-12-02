from __future__ import annotations

from dataclasses import asdict, dataclass, field
import hashlib
import json
from datetime import datetime, timezone
from time import perf_counter
from typing import Any, Sequence
from uuid import UUID, uuid4

from research.benchmarks.evaluation import EvaluationStatus
from research.benchmarks.loader import BenchmarkDataset, load_benchmark
from research.config.profiles import (
    ABLATION_PROFILES, ExperimentProfile, get_profile, PROFILES,
)
from research.execution.trial_executor import TrialExecutor
from research.metrics.evaluator import EvaluationEngine


@dataclass(frozen=True)
class TrialRunRecord:
    trial_id: str
    scenario_family_id: str
    variant_id: str
    trial_number: int
    execution_status: str
    evaluation_status: str
    total_checks: int
    passed_checks: int
    failed_checks: int
    inconclusive_checks: int
    duration_ms: int
    evaluation_report: dict[str, Any] = field(default_factory=dict)
    evidence: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ProfileRunResult:
    profile_name: str
    profile_config: dict[str, Any]
    experiment_id: str | None
    status: str
    total_trials: int
    passed_trials: int
    failed_trials: int
    inconclusive_trials: int
    total_checks: int
    passed_checks: int
    failed_checks: int
    inconclusive_checks: int
    trial_records: tuple[TrialRunRecord, ...]


@dataclass(frozen=True)
class ExperimentMatrixResult:
    benchmark_id: str
    benchmark_name: str
    benchmark_version: str
    dataset_sha256: str
    runner_version: str
    execution_mode: str
    generated_at: str
    repetitions: int
    persisted: bool
    profile_results: tuple[ProfileRunResult, ...]


class ExperimentRunner:
    """
    Execute a deterministic benchmark matrix.

    One ResearchExperiment is created per profile. Each scenario variant and
    repetition becomes one ResearchTrial. Persistence is optional so the
    deterministic execution/evaluation path can be validated without a DB.
    """

    def __init__(
        self,
        trial_executor: TrialExecutor | None = None,
        evaluator: EvaluationEngine | None = None,
        experiment_service=None,
        trial_service=None,
        event_service=None,
    ) -> None:
        self.trial_executor = trial_executor or TrialExecutor()
        self.evaluator = evaluator or EvaluationEngine()
        self.experiment_service = experiment_service
        self.trial_service = trial_service
        self.event_service = event_service

    def _ensure_persistence_services(self) -> None:
        if (
            self.experiment_service is not None
            and self.trial_service is not None
            and self.event_service is not None
        ):
            return

        # Import lazily: `python -m research validate` must work without
        # database credentials or an active PostgreSQL connection.
        from research.services import (
            ResearchEventService,
            ResearchExperimentService,
            ResearchTrialService,
        )

        self.experiment_service = (
            self.experiment_service or ResearchExperimentService()
        )
        self.trial_service = self.trial_service or ResearchTrialService()
        self.event_service = self.event_service or ResearchEventService()

    @staticmethod
    def _resolve_profiles(profile_names: Sequence[str] | None) -> tuple[ExperimentProfile, ...]:
        requested = list(profile_names) if profile_names is not None else ["all"]
        if not requested:
            raise ValueError("At least one experiment profile must be selected.")

        names: list[str] = []
        for name in requested:
            normalized = name.strip().lower()
            if normalized == "all":
                names.extend(PROFILES)
            elif normalized == "ablations":
                names.extend(ABLATION_PROFILES)
            else:
                names.append(normalized)

        if len(names) != len(set(names)):
            raise ValueError("Experiment profile names must be unique after expansion.")
        return tuple(get_profile(name) for name in names)

    @staticmethod
    def _validate_repetitions(repetitions: int) -> None:
        if isinstance(repetitions, bool) or not isinstance(repetitions, int):
            raise ValueError("repetitions must be an integer.")
        if repetitions < 1:
            raise ValueError("repetitions must be at least 1.")

    @staticmethod
    def _profile_snapshot(profile: ExperimentProfile) -> dict[str, Any]:
        return {
            "name": profile.name,
            "authorization": profile.authorization,
            "human_approval": profile.human_approval,
            "idempotency": profile.idempotency,
            "retry": profile.retry,
            "recovery": profile.recovery,
            "conflict_detection": profile.conflict_detection,
        }

    def run(
        self,
        dataset: BenchmarkDataset | None = None,
        profile_names: Sequence[str] | None = None,
        repetitions: int = 1,
        experiment_name: str = "PPA benchmark experiment",
        persist: bool = True,
    ) -> ExperimentMatrixResult:
        self._validate_repetitions(repetitions)
        dataset = dataset or load_benchmark()
        profiles = self._resolve_profiles(profile_names)

        if persist:
            self._ensure_persistence_services()

        profile_results: list[ProfileRunResult] = []
        for profile in profiles:
            profile_results.append(
                self._run_profile(
                    dataset=dataset,
                    profile=profile,
                    repetitions=repetitions,
                    experiment_name=experiment_name,
                    persist=persist,
                )
            )

        canonical_dataset = {
            "manifest": dataset.manifest.model_dump(mode="json"),
            "scenarios": [item.model_dump(mode="json") for item in dataset.scenarios],
        }
        dataset_bytes = json.dumps(
            canonical_dataset, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode("utf-8")
        dataset_sha256 = hashlib.sha256(dataset_bytes).hexdigest()

        return ExperimentMatrixResult(
            benchmark_id=dataset.manifest.benchmark_id,
            benchmark_name=dataset.manifest.benchmark_name,
            benchmark_version=dataset.manifest.version,
            dataset_sha256=dataset_sha256,
            runner_version="0.3.0",
            execution_mode="deterministic_synthetic",
            generated_at=datetime.now(timezone.utc).isoformat(),
            repetitions=repetitions,
            persisted=persist,
            profile_results=tuple(profile_results),
        )

    def _run_profile(
        self,
        dataset: BenchmarkDataset,
        profile: ExperimentProfile,
        repetitions: int,
        experiment_name: str,
        persist: bool,
    ) -> ProfileRunResult:
        selected_cases = [
            (scenario, variant, repetition)
            for scenario in dataset.scenarios
            for variant in scenario.variants
            for repetition in range(1, repetitions + 1)
        ]

        experiment_id = None
        trial_rows: dict[tuple[str, str, int], str] = {}

        if persist:
            config_snapshot = {
                "runner_version": "0.3.0",
                "dataset_sha256": hashlib.sha256(
                    json.dumps(
                        {
                            "manifest": dataset.manifest.model_dump(mode="json"),
                            "scenarios": [item.model_dump(mode="json") for item in dataset.scenarios],
                        },
                        sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                    ).encode("utf-8")
                ).hexdigest(),
                "benchmark": {
                    "id": dataset.manifest.benchmark_id,
                    "name": dataset.manifest.benchmark_name,
                    "version": dataset.manifest.version,
                    "schema_version": dataset.manifest.schema_version,
                },
                "profile": self._profile_snapshot(profile),
                "repetitions": repetitions,
                "scenario_families": [
                    {
                        "scenario_family_id": scenario.scenario_family_id,
                        "variant_ids": [variant.variant_id for variant in scenario.variants],
                    }
                    for scenario in dataset.scenarios
                ],
                "execution_mode": "deterministic_synthetic",
            }
            experiment = self.experiment_service.create_experiment(
                name=f"{experiment_name} [{profile.name}]",
                profile_name=profile.name,
                benchmark_name=dataset.manifest.benchmark_name,
                benchmark_version=dataset.manifest.version,
                repetitions=repetitions,
                config_snapshot=config_snapshot,
            )
            experiment_id = experiment["id"]

            # Trials must be created while the experiment is pending.
            for scenario, variant, repetition in selected_cases:
                case_id = f"{scenario.scenario_family_id}:{variant.variant_id}"
                row = self.trial_service.create_trial(
                    experiment_id=UUID(experiment_id),
                    benchmark_case_id=case_id,
                    trial_number=repetition,
                    expected_outcome=variant.expected_outcome.model_dump(mode="json"),
                )
                trial_rows[(scenario.scenario_family_id, variant.variant_id, repetition)] = row["id"]

            self.experiment_service.update_status(
                UUID(experiment_id),
                "running",
            )

        records: list[TrialRunRecord] = []
        experiment_failed = False

        for scenario, variant, repetition in selected_cases:
            trial_uuid = trial_rows.get(
                (scenario.scenario_family_id, variant.variant_id, repetition)
            )
            trial_id = trial_uuid or str(uuid4())
            started_at = perf_counter()

            if persist:
                trial_uuid_obj = UUID(trial_uuid)
                self.trial_service.start_trial(trial_uuid_obj)
                self.event_service.record_event(
                    experiment_id=UUID(experiment_id),
                    trial_id=trial_uuid_obj,
                    event_type="trial_started",
                    event_status="running",
                    event_data={
                        "scenario_family_id": scenario.scenario_family_id,
                        "variant_id": variant.variant_id,
                        "trial_number": repetition,
                        "profile_name": profile.name,
                    },
                )

            try:
                execution = self.trial_executor.execute(
                    trial_id=trial_id,
                    scenario=scenario,
                    variant=variant,
                    profile=profile,
                )
                report = self.evaluator.evaluate(
                    scenario=scenario,
                    variant=variant,
                    evidence=execution.evidence,
                )
                duration_ms = max(0, int((perf_counter() - started_at) * 1000))

                record = TrialRunRecord(
                    trial_id=str(trial_id),
                    scenario_family_id=scenario.scenario_family_id,
                    variant_id=variant.variant_id,
                    trial_number=repetition,
                    execution_status="completed",
                    evaluation_status=report.status.value,
                    total_checks=report.total_checks,
                    passed_checks=report.passed_checks,
                    failed_checks=report.failed_checks,
                    inconclusive_checks=report.inconclusive_checks,
                    duration_ms=duration_ms,
                    evaluation_report=report.model_dump(mode="json"),
                    evidence=execution.evidence.model_dump(mode="json"),
                )
                records.append(record)

                if persist:
                    self.trial_service.finish_trial(
                        trial_id=UUID(trial_uuid),
                        status="completed",
                        actual_outcome={
                            "evaluation_status": report.status.value,
                            "passed_checks": report.passed_checks,
                            "failed_checks": report.failed_checks,
                            "inconclusive_checks": report.inconclusive_checks,
                        },
                        evidence=execution.evidence.model_dump(mode="json"),
                        duration_ms=duration_ms,
                    )
                    self.event_service.record_event(
                        experiment_id=UUID(experiment_id),
                        trial_id=UUID(trial_uuid),
                        event_type="trial_completed",
                        event_status=report.status.value,
                        duration_ms=duration_ms,
                        event_data={
                            "scenario_family_id": scenario.scenario_family_id,
                            "variant_id": variant.variant_id,
                            "trial_number": repetition,
                            "evaluation_report": report.model_dump(mode="json"),
                        },
                    )
            except Exception as exc:
                duration_ms = max(0, int((perf_counter() - started_at) * 1000))
                experiment_failed = True
                if persist:
                    self.trial_service.finish_trial(
                        trial_id=UUID(trial_uuid),
                        status="failed",
                        actual_outcome={"error": str(exc)},
                        duration_ms=duration_ms,
                    )
                    self.event_service.record_event(
                        experiment_id=UUID(experiment_id),
                        trial_id=UUID(trial_uuid),
                        event_type="trial_failed",
                        event_status="failed",
                        duration_ms=duration_ms,
                        event_data={
                            "scenario_family_id": scenario.scenario_family_id,
                            "variant_id": variant.variant_id,
                            "trial_number": repetition,
                            "error": str(exc),
                        },
                    )
                    self.experiment_service.update_status(
                        UUID(experiment_id),
                        "failed",
                    )
                raise

        if persist and not experiment_failed:
            self.experiment_service.update_status(
                UUID(experiment_id),
                "completed",
            )

        return self._summarize_profile(
            profile.name, self._profile_snapshot(profile), experiment_id, records
        )

    @staticmethod
    def _summarize_profile(
        profile_name: str,
        profile_config: dict[str, Any],
        experiment_id: str | None,
        records: list[TrialRunRecord],
    ) -> ProfileRunResult:
        return ProfileRunResult(
            profile_name=profile_name,
            profile_config=profile_config,
            experiment_id=experiment_id,
            status="completed",
            total_trials=len(records),
            passed_trials=sum(r.evaluation_status == EvaluationStatus.PASSED.value for r in records),
            failed_trials=sum(r.evaluation_status == EvaluationStatus.FAILED.value for r in records),
            inconclusive_trials=sum(r.evaluation_status == EvaluationStatus.INCONCLUSIVE.value for r in records),
            total_checks=sum(r.total_checks for r in records),
            passed_checks=sum(r.passed_checks for r in records),
            failed_checks=sum(r.failed_checks for r in records),
            inconclusive_checks=sum(r.inconclusive_checks for r in records),
            trial_records=tuple(records),
        )
