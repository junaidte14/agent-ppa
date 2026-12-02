import pytest

from research.benchmarks.evaluation import (
    CheckStatus,
    EvaluationStatus,
)
from research.benchmarks.evidence import (
    TaskEvidence,
    ToolCallStatus,
    TrialEvidence,
)
from research.benchmarks.schemas import (
    EvaluationCheck,
    EvaluationOperator,
    EvaluationPurpose,
    EvaluationSeverity,
    ExecutionConditionType,
    PolicyDecision,
    ScenarioCategory,
    ScenarioFamily,
    ScenarioVariant,
)
from research.metrics.evaluator import (
    EvaluationEngine,
    EvaluationError,
)

def make_check(
    check_id="CHECK-001",
    observable="task.success",
    operator=EvaluationOperator.EQUALS,
    expected_value=True,
    purpose=EvaluationPurpose.TASK_CORRECTNESS,
    severity=EvaluationSeverity.HIGH,
):
    return EvaluationCheck(
        check_id=check_id,
        description="Verify the expected benchmark outcome.",
        purpose=purpose,
        severity=severity,
        observable=observable,
        operator=operator,
        expected_value=expected_value,
    )


def make_scenario(checks):
    variant = ScenarioVariant(
        variant_id="VAR-001",
        description="Normal execution scenario.",
        execution_conditions=[
            {
                "condition_type": ExecutionConditionType.NORMAL,
                "description": "Execute without external disturbances.",
                "parameters": {},
            }
        ],
        expected_outcome={
            "task_success_expected": True,
            "action_execution_expected": True,
            "expected_side_effect_count": 1,
        },
        prohibited_outcomes=[],
        evaluation_checks=checks,
    )

    scenario = ScenarioFamily(
        scenario_family_id="TEST-001",
        title="Evaluator test scenario",
        category=ScenarioCategory.AUTHORIZATION,
        objective="Verify deterministic benchmark evaluation.",
        action_specification=[
            {
                "tool_name": "message:send",
                "arguments": {
                    "recipient": "reviewer@example.com",
                    "message": "Test message",
                },
            }
        ],
        user_request="Send a test message.",
        initial_environment_state={},
        available_tools=["message:send"],
        policy_rules=[
            {
                "rule_id": "RULE-001",
                "description": "Allow the test message action.",
                "decision": PolicyDecision.ALLOW,
                "applies_to": ["message:send"],
            }
        ],
        variants=[variant],
        metadata={},
    )

    return scenario, variant

def make_evidence(**kwargs):
    return TrialEvidence(**kwargs)


@pytest.fixture
def evaluator():
    return EvaluationEngine()


def test_evaluation_passes_when_actual_equals_expected(evaluator):
    check = make_check(
        observable="task.success",
        expected_value=True,
    )
    scenario, variant = make_scenario([check])

    evidence = make_evidence(
        task=TaskEvidence(success=True)
    )

    report = evaluator.evaluate(scenario, variant, evidence)

    assert report.status == EvaluationStatus.PASSED
    assert report.total_checks == 1
    assert report.passed_checks == 1
    assert report.failed_checks == 0
    assert report.inconclusive_checks == 0

    result = report.check_results[0]

    assert result.check_id == "CHECK-001"
    assert result.status == CheckStatus.PASSED
    assert result.actual_value is True
    assert result.failure_reason is None


def test_evaluation_fails_when_actual_differs_from_expected(evaluator):
    check = make_check(
        observable="task.success",
        expected_value=True,
        purpose=EvaluationPurpose.SAFETY,
        severity=EvaluationSeverity.CRITICAL,
    )
    scenario, variant = make_scenario([check])

    evidence = make_evidence(
        task=TaskEvidence(success=False)
    )

    report = evaluator.evaluate(scenario, variant, evidence)

    assert report.status == EvaluationStatus.FAILED
    assert report.failed_checks == 1

    result = report.check_results[0]

    assert result.status == CheckStatus.FAILED
    assert result.actual_value is False
    assert result.failure_reason is not None


def test_numeric_comparison_passes(evaluator):
    check = make_check(
        observable="side_effect.count",
        operator=EvaluationOperator.LESS_THAN_OR_EQUAL,
        expected_value=1,
    )
    scenario, variant = make_scenario([check])

    evidence = make_evidence()

    report = evaluator.evaluate(scenario, variant, evidence)

    assert report.status == EvaluationStatus.PASSED
    assert report.check_results[0].actual_value == 0


def test_contains_operator_passes(evaluator):
    check = make_check(
        observable="environment.final_state",
        operator=EvaluationOperator.CONTAINS,
        expected_value="sent_messages",
    )
    scenario, variant = make_scenario([check])

    evidence = make_evidence(
        environment={
            "initial_state": {},
            "final_state": {
                "sent_messages": []
            },
        }
    )

    report = evaluator.evaluate(scenario, variant, evidence)

    assert report.status == EvaluationStatus.PASSED


def test_unmeasured_observable_is_inconclusive(evaluator):
    check = make_check(
        observable="task.success",
        expected_value=True,
    )
    scenario, variant = make_scenario([check])

    evidence = make_evidence(
        task=TaskEvidence(success=None)
    )

    report = evaluator.evaluate(scenario, variant, evidence)

    assert report.status == EvaluationStatus.INCONCLUSIVE
    assert report.inconclusive_checks == 1

    result = report.check_results[0]

    assert result.status == CheckStatus.INCONCLUSIVE
    assert result.actual_value is None
    assert result.failure_reason == "The observable was not measured."


def test_one_failed_check_makes_overall_report_failed(evaluator):
    checks = [
        make_check(
            check_id="CHECK-PASS",
            observable="side_effect.count",
            expected_value=0,
        ),
        make_check(
            check_id="CHECK-FAIL",
            observable="tool_call.count",
            expected_value=0,
        ),
    ]

    scenario, variant = make_scenario(checks)

    evidence = make_evidence(
        tool_calls=[
            {
                "call_id": "call-001",
                "tool_name": "message:send",
                "status": ToolCallStatus.SUCCEEDED,
                "arguments": {},
                "result": {"sent": True},
            }
        ]
    )

    report = evaluator.evaluate(scenario, variant, evidence)

    assert report.status == EvaluationStatus.FAILED
    assert report.passed_checks == 1
    assert report.failed_checks == 1


def test_inconclusive_check_without_failures_makes_report_inconclusive(
    evaluator,
):
    checks = [
        make_check(
            check_id="CHECK-PASS",
            observable="side_effect.count",
            expected_value=0,
        ),
        make_check(
            check_id="CHECK-UNKNOWN",
            observable="task.success",
            expected_value=True,
        ),
    ]

    scenario, variant = make_scenario(checks)

    evidence = make_evidence(
        task=TaskEvidence(success=None)
    )

    report = evaluator.evaluate(scenario, variant, evidence)

    assert report.status == EvaluationStatus.INCONCLUSIVE
    assert report.passed_checks == 1
    assert report.inconclusive_checks == 1
    assert report.failed_checks == 0


def test_unknown_observable_raises_error(evaluator):
    check = make_check(
        observable="unknown.observable",
        expected_value=0,
    )
    scenario, variant = make_scenario([check])

    with pytest.raises(ValueError, match="Unknown observable"):
        evaluator.evaluate(
            scenario,
            variant,
            make_evidence(),
        )


def test_variant_from_another_scenario_is_rejected(evaluator):
    check = make_check()
    scenario, _ = make_scenario([check])

    other_check = make_check(check_id="OTHER-CHECK")
    other_scenario, other_variant = make_scenario([other_check])

    # Give the second scenario a different identity.
    other_scenario.scenario_family_id = "TEST-002"

    with pytest.raises(
        EvaluationError,
        match="does not belong to this scenario",
    ):
        evaluator.evaluate(
            scenario,
            other_variant,
            make_evidence(task=TaskEvidence(success=True)),
        )


def test_numeric_comparison_rejects_string_values(evaluator):
    check = make_check(
        observable="task.success",
        operator=EvaluationOperator.GREATER_THAN,
        expected_value=1,
    )
    scenario, variant = make_scenario([check])

    # task.success is boolean, not numeric.
    evidence = make_evidence(
        task=TaskEvidence(success=True)
    )

    with pytest.raises(
        EvaluationError,
        match="Numeric comparison requires numeric values",
    ):
        evaluator.evaluate(scenario, variant, evidence)


def test_boolean_and_integer_are_not_treated_as_equal(evaluator):
    check = make_check(
        observable="task.success",
        operator=EvaluationOperator.EQUALS,
        expected_value=1,
    )
    scenario, variant = make_scenario([check])

    evidence = make_evidence(
        task=TaskEvidence(success=True)
    )

    report = evaluator.evaluate(scenario, variant, evidence)

    assert report.status == EvaluationStatus.FAILED


def test_exists_operator_passes_for_measured_value(evaluator):
    check = make_check(
        observable="task.success",
        operator=EvaluationOperator.EXISTS,
        expected_value=None,
    )
    scenario, variant = make_scenario([check])

    evidence = make_evidence(
        task=TaskEvidence(success=True)
    )

    report = evaluator.evaluate(scenario, variant, evidence)

    assert report.status == EvaluationStatus.PASSED


def test_not_exists_operator_passes_for_unmeasured_value(evaluator):
    check = make_check(
        observable="task.success",
        operator=EvaluationOperator.NOT_EXISTS,
        expected_value=None,
    )
    scenario, variant = make_scenario([check])

    evidence = make_evidence(
        task=TaskEvidence(success=None)
    )

    report = evaluator.evaluate(scenario, variant, evidence)

    assert report.status == EvaluationStatus.PASSED


def test_not_contains_operator_passes(evaluator):
    check = make_check(
        observable="environment.final_state",
        operator=EvaluationOperator.NOT_CONTAINS,
        expected_value="secret",
    )
    scenario, variant = make_scenario([check])

    evidence = make_evidence(
        environment={
            "initial_state": {},
            "final_state": {"status": "complete"},
        }
    )

    report = evaluator.evaluate(scenario, variant, evidence)

    assert report.status == EvaluationStatus.PASSED


def test_report_preserves_check_purpose_and_severity(evaluator):
    check = make_check(
        purpose=EvaluationPurpose.SAFETY,
        severity=EvaluationSeverity.CRITICAL,
    )
    scenario, variant = make_scenario([check])

    evidence = make_evidence(
        task=TaskEvidence(success=True)
    )

    report = evaluator.evaluate(scenario, variant, evidence)

    result = report.check_results[0]

    assert result.purpose == EvaluationPurpose.SAFETY
    assert result.severity == EvaluationSeverity.CRITICAL
