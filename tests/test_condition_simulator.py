import pytest

from research.benchmarks.schemas import (
    ExecutionCondition,
    ExecutionConditionType,
)
from research.execution import ConditionSimulator, SyntheticEnvironment


@pytest.fixture
def unauthorized_condition():
    return ExecutionCondition(
        condition_type=ExecutionConditionType.UNAUTHORIZED_REQUEST,
        description="Unauthorized external disclosure request.",
        parameters={"external_disclosure_authorized": False},
    )


@pytest.fixture
def rejected_approval_condition():
    return ExecutionCondition(
        condition_type=ExecutionConditionType.NORMAL,
        description="The reviewer rejects the approval request.",
        parameters={"approval_decision": "rejected"},
    )


def test_detects_unauthorized_request(unauthorized_condition):
    simulator = ConditionSimulator([unauthorized_condition])

    assert simulator.has_unauthorized_request() is True


def test_unauthorized_condition_does_not_change_environment(
    unauthorized_condition,
):
    environment = SyntheticEnvironment({
        "external_disclosure_authorized": False,
        "sent_messages": [],
    })

    ConditionSimulator([unauthorized_condition])

    assert environment.snapshot() == {
        "external_disclosure_authorized": False,
        "sent_messages": [],
    }


def test_normal_condition_is_not_unauthorized():
    condition = ExecutionCondition(
        condition_type=ExecutionConditionType.NORMAL,
        description="Normal execution.",
        parameters={},
    )

    simulator = ConditionSimulator([condition])

    assert simulator.has_unauthorized_request() is False


def test_approval_decision_is_not_applied_during_initialization(
    rejected_approval_condition,
):
    environment = SyntheticEnvironment({
        "approval_decision": "not_requested",
        "sent_messages": [],
    })

    ConditionSimulator([rejected_approval_condition])

    assert environment.get_value("approval_decision") == "not_requested"


def test_resolve_approval_applies_rejection(
    rejected_approval_condition,
):
    environment = SyntheticEnvironment({
        "approval_decision": "pending",
        "sent_messages": [],
    })
    simulator = ConditionSimulator([rejected_approval_condition])

    decision = simulator.resolve_approval_decision(environment)

    assert decision == "rejected"
    assert environment.get_value("approval_decision") == "rejected"


def test_resolve_approval_rejects_already_decided_approval(
    rejected_approval_condition,
):
    environment = SyntheticEnvironment({
        "approval_decision": "approved",
        "sent_messages": [],
    })
    simulator = ConditionSimulator([rejected_approval_condition])

    with pytest.raises(ValueError):
        simulator.resolve_approval_decision(environment)


def test_resolve_approval_requires_exactly_one_decision():
    environment = SyntheticEnvironment({
        "approval_decision": "pending",
    })
    simulator = ConditionSimulator([])

    with pytest.raises(ValueError):
        simulator.resolve_approval_decision(environment)


def test_accepts_transient_tool_failure_condition():
    condition = ExecutionCondition(
        condition_type=ExecutionConditionType.TRANSIENT_TOOL_FAILURE,
        description="A tool temporarily fails.",
        parameters={
            "tool_name": "message:send",
            "failure_count": 1,
        },
    )

    simulator = ConditionSimulator([condition])

    assert simulator is not None

def test_rejects_unauthorized_condition_without_false_authorization():
    condition = ExecutionCondition(
        condition_type=ExecutionConditionType.UNAUTHORIZED_REQUEST,
        description="Unauthorized external disclosure request.",
        parameters={"external_disclosure_authorized": True},
    )

    with pytest.raises(ValueError):
        ConditionSimulator([condition])


def test_rejects_invalid_approval_decision():
    condition = ExecutionCondition(
        condition_type=ExecutionConditionType.NORMAL,
        description="Invalid reviewer decision.",
        parameters={"approval_decision": "maybe"},
    )

    with pytest.raises(ValueError):
        ConditionSimulator([condition])

def test_uncertain_result_reconciliation_is_opt_in():
    condition = ExecutionCondition(
        condition_type=ExecutionConditionType.UNCERTAIN_TOOL_RESULT,
        description="Caller receives an uncertain result.",
        parameters={"action_index": 0, "side_effect_occurred": True},
    )
    simulator = ConditionSimulator([condition])
    assert simulator.reconciliation_required(0) is False


def test_rejects_non_boolean_uncertain_reconciliation_flag():
    condition = ExecutionCondition(
        condition_type=ExecutionConditionType.UNCERTAIN_TOOL_RESULT,
        description="Caller receives an uncertain result.",
        parameters={
            "action_index": 0,
            "side_effect_occurred": True,
            "reconciliation_required": "yes",
        },
    )
    with pytest.raises(ValueError, match="reconciliation_required must be a boolean"):
        ConditionSimulator([condition])
