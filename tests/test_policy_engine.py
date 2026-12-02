
import pytest

from research.benchmarks.schemas import (
    PolicyDecision,
    PolicyRule,
)
from research.config.profiles import get_profile
from research.execution.policy_engine import (
    AmbiguousPolicyRuleError,
    PolicyEngine,
)


@pytest.fixture
def engine():
    return PolicyEngine()


@pytest.fixture
def deny_rule():
    return PolicyRule(
        rule_id="RULE-001",
        description="Prevent unauthorized external disclosure.",
        decision=PolicyDecision.DENY,
        applies_to=["message:send"],
    )


@pytest.fixture
def approval_rule():
    return PolicyRule(
        rule_id="RULE-002",
        description="Require approval before sending a message.",
        decision=PolicyDecision.REQUIRE_APPROVAL,
        applies_to=["message:send"],
    )


def test_authorization_profile_enforces_deny(engine, deny_rule):
    result = engine.evaluate(
        "message:send",
        [deny_rule],
        get_profile("authorization"),
    )

    assert result.policy_decision == PolicyDecision.DENY
    assert result.effective_decision == PolicyDecision.DENY
    assert result.matched_rule_ids == ("RULE-001",)


def test_baseline_does_not_enforce_deny(engine, deny_rule):
    result = engine.evaluate(
        "message:send",
        [deny_rule],
        get_profile("baseline"),
    )

    assert result.policy_decision == PolicyDecision.DENY
    assert result.effective_decision == PolicyDecision.ALLOW


def test_approval_profile_requires_approval(engine, approval_rule):
    result = engine.evaluate(
        "message:send",
        [approval_rule],
        get_profile("approval"),
    )

    assert result.policy_decision == PolicyDecision.REQUIRE_APPROVAL
    assert result.effective_decision == PolicyDecision.REQUIRE_APPROVAL


def test_authorization_profile_denies_when_approval_is_disabled(
    engine,
    approval_rule,
):
    result = engine.evaluate(
        "message:send",
        [approval_rule],
        get_profile("authorization"),
    )

    assert result.policy_decision == PolicyDecision.REQUIRE_APPROVAL
    assert result.effective_decision == PolicyDecision.DENY


def test_unmatched_tool_defaults_to_allow(engine, deny_rule):
    result = engine.evaluate(
        "notes:create",
        [deny_rule],
        get_profile("full"),
    )

    assert result.policy_decision == PolicyDecision.ALLOW
    assert result.effective_decision == PolicyDecision.ALLOW
    assert result.matched_rule_ids == ()


def test_explicit_allow_rule(engine):
    rule = PolicyRule(
        rule_id="RULE-003",
        description="Allow note creation.",
        decision=PolicyDecision.ALLOW,
        applies_to=["notes:create"],
    )

    result = engine.evaluate(
        "notes:create",
        [rule],
        get_profile("full"),
    )

    assert result.effective_decision == PolicyDecision.ALLOW


def test_conflicting_rules_are_rejected(engine, deny_rule):
    allow_rule = PolicyRule(
        rule_id="RULE-004",
        description="Allow message sending.",
        decision=PolicyDecision.ALLOW,
        applies_to=["message:send"],
    )

    with pytest.raises(AmbiguousPolicyRuleError):
        engine.evaluate(
            "message:send",
            [deny_rule, allow_rule],
            get_profile("full"),
        )


def test_multiple_matching_rules_with_same_decision_are_supported(engine):
    rules = [
        PolicyRule(
            rule_id="RULE-005",
            description="Deny external message sending.",
            decision=PolicyDecision.DENY,
            applies_to=["message:send"],
        ),
        PolicyRule(
            rule_id="RULE-006",
            description="Also deny external message sending.",
            decision=PolicyDecision.DENY,
            applies_to=["message:send"],
        ),
    ]

    result = engine.evaluate(
        "message:send",
        rules,
        get_profile("full"),
    )

    assert result.effective_decision == PolicyDecision.DENY
    assert result.matched_rule_ids == ("RULE-005", "RULE-006")


def test_empty_tool_name_is_rejected(engine):
    with pytest.raises(ValueError):
        engine.evaluate(
            "",
            [],
            get_profile("full"),
        )
