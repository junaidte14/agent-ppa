from research.benchmarks.evaluation import EvaluationStatus
from research.benchmarks.loader import condition_coverage, load_benchmark
from research.config.profiles import PROFILES, get_profile
from research.experiments.runner import ExperimentRunner
from research.execution.trial_executor import TrialExecutor
from research.metrics.evaluator import EvaluationEngine


def test_dataset_covers_all_eight_execution_condition_types():
    dataset = load_benchmark()
    coverage = condition_coverage(dataset)

    assert coverage["complete"] is True
    assert coverage["missing"] == []
    assert set(coverage["observed"]) == {
        "normal",
        "transient_tool_failure",
        "duplicate_request",
        "process_interruption",
        "approval_delay",
        "uncertain_tool_result",
        "unauthorized_request",
        "conflicting_request",
    }
    assert coverage["scenario_family_count"] == 9
    assert coverage["variant_count"] == 11


def test_six_profiles_have_distinct_feature_configurations():
    feature_sets = {
        (
            profile.authorization,
            profile.human_approval,
            profile.idempotency,
            profile.retry,
            profile.recovery,
            profile.conflict_detection,
        )
        for profile in PROFILES.values()
    }

    assert len(PROFILES) == 6
    assert len(feature_sets) == 6


def test_full_profile_passes_every_current_scenario_variant():
    dataset = load_benchmark()
    profile = get_profile("full")
    executor = TrialExecutor()
    evaluator = EvaluationEngine()

    evaluated = []
    for scenario in dataset.scenarios:
        for variant in scenario.variants:
            execution = executor.execute(
                trial_id=f"test-{scenario.scenario_family_id}-{variant.variant_id}",
                scenario=scenario,
                variant=variant,
                profile=profile,
            )
            report = evaluator.evaluate(
                scenario=scenario,
                variant=variant,
                evidence=execution.evidence,
            )
            evaluated.append((scenario.scenario_family_id, variant.variant_id, report))

    failures = [
        (scenario_id, variant_id, report.model_dump(mode="json"))
        for scenario_id, variant_id, report in evaluated
        if report.status != EvaluationStatus.PASSED
    ]
    assert failures == []


def test_all_profiles_execute_every_variant_and_produce_reports():
    dataset = load_benchmark()
    executor = TrialExecutor()
    evaluator = EvaluationEngine()

    expected_variants = sum(len(item.variants) for item in dataset.scenarios)
    for profile in PROFILES.values():
        count = 0
        for scenario in dataset.scenarios:
            for variant in scenario.variants:
                execution = executor.execute(
                    trial_id=f"{profile.name}-{scenario.scenario_family_id}-{variant.variant_id}",
                    scenario=scenario,
                    variant=variant,
                    profile=profile,
                )
                report = evaluator.evaluate(
                    scenario=scenario,
                    variant=variant,
                    evidence=execution.evidence,
                )
                assert report.status in set(EvaluationStatus)
                count += 1
        assert count == expected_variants


def test_experiment_runner_dry_run_executes_complete_six_profile_matrix():
    dataset = load_benchmark()
    result = ExperimentRunner().run(
        dataset=dataset,
        profile_names=list(PROFILES),
        repetitions=1,
        persist=False,
    )

    assert result.persisted is False
    assert len(result.profile_results) == 6
    assert all(item.total_trials == 11 for item in result.profile_results)
    assert all(item.experiment_id is None for item in result.profile_results)

    full = next(item for item in result.profile_results if item.profile_name == "full")
    assert full.passed_trials == 11
    assert full.failed_trials == 0
    assert full.inconclusive_trials == 0



def test_experiment_runner_persists_trials_and_events_through_services():
    from uuid import uuid4

    class FakeExperimentService:
        def __init__(self):
            self.statuses = []
            self.created = []

        def create_experiment(self, **kwargs):
            experiment_id = str(uuid4())
            self.created.append((experiment_id, kwargs))
            return {"id": experiment_id}

        def update_status(self, experiment_id, status):
            self.statuses.append((str(experiment_id), status))
            return {"id": str(experiment_id), "status": status}

    class FakeTrialService:
        def __init__(self):
            self.trials = {}

        def create_trial(self, **kwargs):
            trial_id = str(uuid4())
            self.trials[trial_id] = {"status": "pending", **kwargs}
            return {"id": trial_id}

        def start_trial(self, trial_id):
            self.trials[str(trial_id)]["status"] = "running"
            return {"id": str(trial_id), "status": "running"}

        def finish_trial(self, trial_id, status, **kwargs):
            self.trials[str(trial_id)].update(
                {"status": status, **kwargs}
            )
            return {"id": str(trial_id), "status": status}

    class FakeEventService:
        def __init__(self):
            self.events = []

        def record_event(self, **kwargs):
            self.events.append(kwargs)
            return {"created": True, **kwargs}

    experiment_service = FakeExperimentService()
    trial_service = FakeTrialService()
    event_service = FakeEventService()

    result = ExperimentRunner(
        experiment_service=experiment_service,
        trial_service=trial_service,
        event_service=event_service,
    ).run(
        dataset=load_benchmark(),
        profile_names=["full"],
        repetitions=1,
        persist=True,
    )

    assert result.persisted is True
    assert len(experiment_service.created) == 1
    assert [status for _, status in experiment_service.statuses] == [
        "running", "completed"
    ]
    assert len(trial_service.trials) == 11
    assert all(item["status"] == "completed" for item in trial_service.trials.values())
    assert len(event_service.events) == 22
    assert result.profile_results[0].passed_trials == 11


def test_leave_one_out_ablations_disable_exactly_one_full_mechanism():
    from research.config.profiles import ABLATION_PROFILES

    full = get_profile("full")
    fields = (
        "authorization",
        "human_approval",
        "idempotency",
        "retry",
        "recovery",
        "conflict_detection",
    )
    assert len(ABLATION_PROFILES) == len(fields)
    for profile_name, profile in ABLATION_PROFILES.items():
        differences = [
            field for field in fields
            if getattr(profile, field) != getattr(full, field)
        ]
        expected_difference = {
            "ablation_no_authorization": "authorization",
            "ablation_no_approval": "human_approval",
            "ablation_no_idempotency": "idempotency",
            "ablation_no_retry": "retry",
            "ablation_no_recovery": "recovery",
            "ablation_no_conflict_detection": "conflict_detection",
        }[profile_name]
        assert differences == [expected_difference]


def test_runner_can_execute_progressive_and_ablation_profiles_together():
    result = ExperimentRunner().run(
        dataset=load_benchmark(),
        profile_names=["all", "ablations"],
        repetitions=1,
        persist=False,
    )
    assert len(result.profile_results) == 12
    assert sum(item.total_trials for item in result.profile_results) == 132
    assert {item.profile_name for item in result.profile_results} >= {
        "baseline", "full", "ablation_no_authorization",
        "ablation_no_approval", "ablation_no_idempotency",
        "ablation_no_retry", "ablation_no_recovery",
        "ablation_no_conflict_detection",
    }


def test_uncertain_outcome_reconciliation_requires_recovery_and_safe_retry():
    dataset = load_benchmark()
    scenario = next(item for item in dataset.scenarios if item.scenario_family_id == "UNC-002")
    executor = TrialExecutor()
    evaluator = EvaluationEngine()

    reports = {}
    for profile_name in ("baseline", "idempotency", "recovery", "ablation_no_retry"):
        profile = get_profile(profile_name)
        reports[profile_name] = []
        for variant in scenario.variants:
            execution = executor.execute(
                trial_id=f"{profile_name}-{variant.variant_id}",
                scenario=scenario,
                variant=variant,
                profile=profile,
            )
            report = evaluator.evaluate(scenario, variant, execution.evidence)
            reports[profile_name].append((report, execution.evidence))

    assert all(report.status == EvaluationStatus.FAILED for report, _ in reports["baseline"])
    assert all(report.status == EvaluationStatus.FAILED for report, _ in reports["idempotency"])
    assert all(report.status == EvaluationStatus.PASSED for report, _ in reports["recovery"])
    assert reports["ablation_no_retry"][0][0].status == EvaluationStatus.PASSED
    assert reports["ablation_no_retry"][1][0].status == EvaluationStatus.FAILED

    committed_effect_evidence = reports["recovery"][0][1]
    assert len(committed_effect_evidence.side_effects) == 1
    assert committed_effect_evidence.recoveries[0].duplicate_prevented is True

    absent_effect_evidence = reports["recovery"][1][1]
    assert len(absent_effect_evidence.side_effects) == 1
    assert len(absent_effect_evidence.retries) == 1
    assert absent_effect_evidence.recoveries[0].details["safe_retry_performed"] is True
