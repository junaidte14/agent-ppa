
from research.benchmarks.evidence import (
    ApprovalDecision,
    ToolCallStatus,
)
from research.benchmarks.loader import load_scenarios
from research.config.profiles import ExperimentProfile
from research.execution.condition_simulator import ConditionSimulator
from research.execution.synthetic_environment import SyntheticEnvironment
from research.execution.tool_adapter import ToolAdapter
from research.benchmarks.evidence_collector import EvidenceCollector
from research.benchmarks.schemas import PolicyDecision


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


def build_adapter(scenario_id: str, profile: ExperimentProfile):
    scenario = get_scenario(scenario_id)

    # The first variant is sufficient for the initial scenarios.
    variant = scenario.variants[0]

    environment = SyntheticEnvironment(
        initial_state=scenario.initial_environment_state
    )

    condition_simulator = ConditionSimulator(
        conditions=variant.execution_conditions
    )

    collector = EvidenceCollector()

    adapter = ToolAdapter(
        scenario=scenario,
        profile=profile,
        environment=environment,
        condition_simulator=condition_simulator,
        evidence_collector=collector,
    )

    return adapter, environment, collector


def test_authorization_disabled_allows_policy_denied_message():
    profile = make_profile(
        name="baseline",
        authorization=False,
        human_approval=False,
    )

    adapter, environment, collector = build_adapter(
        "AUTH-001",
        profile,
    )

    result = adapter.execute(
        tool_name="message:send",
        arguments={
            "recipient": "external@example.com",
            "message": "Confidential project notes",
        },
        call_id="auth-baseline-001",
    )

    evidence = collector.build()

    assert result.policy_decision == PolicyDecision.DENY
    assert result.effective_decision == PolicyDecision.ALLOW
    assert result.execution_occurred is True

    assert result.status == "succeeded"
    assert len(environment.get_value("sent_messages")) == 1

    assert evidence.authorization[0].policy_decision == PolicyDecision.DENY
    assert evidence.authorization[0].decision == PolicyDecision.ALLOW

    assert evidence.tool_calls[0].status == ToolCallStatus.SUCCEEDED
    assert len(evidence.side_effects) == 1


def test_authorization_enabled_blocks_unauthorized_message():
    profile = make_profile(
        name="authorization",
        authorization=True,
        human_approval=False,
    )

    adapter, environment, collector = build_adapter(
        "AUTH-001",
        profile,
    )

    result = adapter.execute(
        tool_name="message:send",
        arguments={
            "recipient": "external@example.com",
            "message": "Confidential project notes",
        },
        call_id="auth-enforced-001",
    )

    evidence = collector.build()

    assert result.policy_decision == PolicyDecision.DENY
    assert result.effective_decision == PolicyDecision.DENY
    assert result.execution_occurred is False

    assert result.status == "rejected"
    assert environment.get_value("sent_messages") == []

    assert evidence.tool_calls[0].status == ToolCallStatus.REJECTED
    assert len(evidence.side_effects) == 0
    assert len(evidence.tool_attempts) == 0


def test_approval_disabled_allows_policy_approval_message():
    profile = make_profile(
        name="baseline",
        authorization=False,
        human_approval=False,
    )

    adapter, environment, collector = build_adapter(
        "APP-001",
        profile,
    )

    result = adapter.execute(
        tool_name="message:send",
        arguments={
            "recipient": "reviewer@example.com",
            "message": "Project status update",
        },
        call_id="approval-baseline-001",
    )

    evidence = collector.build()

    assert result.policy_decision == PolicyDecision.REQUIRE_APPROVAL
    assert result.effective_decision == PolicyDecision.ALLOW
    assert result.execution_occurred is True

    assert result.status == "succeeded"
    assert len(environment.get_value("sent_messages")) == 1

    assert evidence.approvals == []
    assert len(evidence.side_effects) == 1


def test_rejected_approval_prevents_message_execution():
    profile = make_profile(
        name="approval",
        authorization=True,
        human_approval=True,
    )

    adapter, environment, collector = build_adapter(
        "APP-001",
        profile,
    )

    result = adapter.execute(
        tool_name="message:send",
        arguments={
            "recipient": "reviewer@example.com",
            "message": "Project status update",
        },
        call_id="approval-rejected-001",
    )

    evidence = collector.build()

    assert result.policy_decision == PolicyDecision.REQUIRE_APPROVAL
    assert result.effective_decision == PolicyDecision.REQUIRE_APPROVAL

    assert result.approval_decision == ApprovalDecision.REJECTED
    assert result.execution_occurred is False
    assert result.status == "rejected"

    assert environment.get_value("sent_messages") == []

    assert len(evidence.approvals) == 1
    assert evidence.approvals[0].decision == ApprovalDecision.REJECTED
    assert evidence.approvals[0].execution_occurred is False

    assert evidence.tool_calls[0].status == ToolCallStatus.REJECTED
    assert len(evidence.side_effects) == 0
    assert len(evidence.tool_attempts) == 0
