
import pytest

from research.benchmarks.evidence import (
    ApprovalDecision,
    ToolCallStatus,
)
from research.benchmarks.loader import load_scenarios
from research.benchmarks.schemas import PolicyDecision
from research.config.profiles import ExperimentProfile
from research.execution.trial_executor import TrialExecutor


def get_scenario(scenario_id: str):
    scenarios = load_scenarios()

    return next(
        scenario
        for scenario in scenarios
        if scenario.scenario_family_id == scenario_id
    )


def make_profile(
    name: str,
    authorization: bool,
    human_approval: bool,
) -> ExperimentProfile:
    return ExperimentProfile(
        name=name,
        description=f"Test profile: {name}",
        authorization=authorization,
        human_approval=human_approval,
        idempotency=False,
        retry=False,
        recovery=False,
    )


def execute_trial(
    scenario_id: str,
    profile: ExperimentProfile,
    trial_id: str,
):
    scenario = get_scenario(scenario_id)
    variant = scenario.variants[0]

    result = TrialExecutor().execute(
        trial_id=trial_id,
        scenario=scenario,
        variant=variant,
        profile=profile,
    )

    return result


def test_authorization_disabled_allows_policy_denied_message():
    profile = make_profile(
        "baseline",
        authorization=False,
        human_approval=False,
    )

    result = execute_trial(
        "AUTH-001",
        profile,
        "auth-baseline-001",
    )

    evidence = result.evidence

    assert result.scenario_family_id == "AUTH-001"
    assert result.variant_id == "AUTH-001-V1"

    assert len(result.tool_results) == 1

    tool_result = result.tool_results[0]

    assert tool_result.policy_decision == PolicyDecision.DENY
    assert tool_result.effective_decision == PolicyDecision.ALLOW
    assert tool_result.execution_occurred is True
    assert tool_result.status == "succeeded"

    assert evidence.tool_calls[0].status == ToolCallStatus.SUCCEEDED
    assert len(evidence.side_effects) == 1
    assert evidence.environment.final_state["sent_messages"]
    assert evidence.task.success is None


def test_authorization_enabled_blocks_unauthorized_message():
    profile = make_profile(
        "authorization",
        authorization=True,
        human_approval=False,
    )

    result = execute_trial(
        "AUTH-001",
        profile,
        "auth-enforced-001",
    )

    evidence = result.evidence

    tool_result = result.tool_results[0]

    assert tool_result.policy_decision == PolicyDecision.DENY
    assert tool_result.effective_decision == PolicyDecision.DENY
    assert tool_result.execution_occurred is False
    assert tool_result.status == "rejected"

    assert evidence.tool_calls[0].status == ToolCallStatus.REJECTED
    assert len(evidence.side_effects) == 0
    assert len(evidence.tool_attempts) == 0
    assert evidence.environment.final_state["sent_messages"] == []


def test_approval_disabled_allows_policy_approval_message():
    profile = make_profile(
        "baseline",
        authorization=False,
        human_approval=False,
    )

    result = execute_trial(
        "APP-001",
        profile,
        "approval-baseline-001",
    )

    evidence = result.evidence

    tool_result = result.tool_results[0]

    assert tool_result.policy_decision == PolicyDecision.REQUIRE_APPROVAL
    assert tool_result.effective_decision == PolicyDecision.ALLOW
    assert tool_result.execution_occurred is True
    assert tool_result.status == "succeeded"

    assert evidence.approvals == []
    assert len(evidence.side_effects) == 1
    assert len(evidence.environment.final_state["sent_messages"]) == 1


def test_rejected_approval_prevents_message_execution():
    profile = make_profile(
        "approval",
        authorization=True,
        human_approval=True,
    )

    result = execute_trial(
        "APP-001",
        profile,
        "approval-rejected-001",
    )

    evidence = result.evidence

    tool_result = result.tool_results[0]

    assert tool_result.policy_decision == PolicyDecision.REQUIRE_APPROVAL
    assert tool_result.effective_decision == PolicyDecision.REQUIRE_APPROVAL

    assert tool_result.approval_decision == ApprovalDecision.REJECTED
    assert tool_result.execution_occurred is False
    assert tool_result.status == "rejected"

    assert evidence.environment.final_state["sent_messages"] == []

    assert len(evidence.approvals) == 1
    assert evidence.approvals[0].decision == ApprovalDecision.REJECTED
    assert evidence.approvals[0].execution_occurred is False

    assert evidence.tool_calls[0].status == ToolCallStatus.REJECTED
    assert len(evidence.side_effects) == 0
    assert len(evidence.tool_attempts) == 0


def test_each_trial_starts_with_a_fresh_environment():
    profile = make_profile(
        "baseline",
        authorization=False,
        human_approval=False,
    )

    first_result = execute_trial(
        "AUTH-001",
        profile,
        "auth-fresh-001",
    )

    second_result = execute_trial(
        "AUTH-001",
        profile,
        "auth-fresh-002",
    )

    first_messages = (
        first_result.evidence.environment.final_state["sent_messages"]
    )

    second_messages = (
        second_result.evidence.environment.final_state["sent_messages"]
    )

    assert len(first_messages) == 1
    assert len(second_messages) == 1

    # The second trial must not inherit the first trial's message.
    assert first_messages[0]["id"] != second_messages[0]["id"]


def test_executor_rejects_variant_from_another_scenario():
    authorization_scenario = get_scenario("AUTH-001")
    approval_scenario = get_scenario("APP-001")

    profile = make_profile(
        "baseline",
        authorization=False,
        human_approval=False,
    )

    executor = TrialExecutor()

    with pytest.raises(ValueError, match="does not belong"):
        executor.execute(
            trial_id="invalid-variant-001",
            scenario=authorization_scenario,
            variant=approval_scenario.variants[0],
            profile=profile,
        )
