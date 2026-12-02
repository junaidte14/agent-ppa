
from __future__ import annotations

from dataclasses import dataclass

from research.benchmarks.schemas import (
    PolicyDecision,
    PolicyRule,
)
from research.config.profiles import ExperimentProfile


class AmbiguousPolicyRuleError(ValueError):
    """Raised when applicable policy rules disagree."""


@dataclass(frozen=True)
class PolicyEvaluation:
    tool_name: str
    policy_decision: PolicyDecision
    effective_decision: PolicyDecision
    matched_rule_ids: tuple[str, ...]
    authorization_enabled: bool
    human_approval_enabled: bool
    reason: str


class PolicyEngine:
    """
    Resolves benchmark policy rules and applies research-profile settings.

    This component does not execute tools or modify the environment.
    """

    def evaluate(
        self,
        tool_name: str,
        policy_rules: list[PolicyRule],
        profile: ExperimentProfile,
    ) -> PolicyEvaluation:

        if not isinstance(tool_name, str) or not tool_name.strip():
            raise ValueError("tool_name must be a non-empty string.")

        matching_rules = [
            rule
            for rule in policy_rules
            if tool_name in rule.applies_to
        ]

        if not matching_rules:
            return PolicyEvaluation(
                tool_name=tool_name,
                policy_decision=PolicyDecision.ALLOW,
                effective_decision=PolicyDecision.ALLOW,
                matched_rule_ids=(),
                authorization_enabled=profile.authorization,
                human_approval_enabled=profile.human_approval,
                reason="No applicable policy rule; defaulting to allow.",
            )

        decisions = {
            rule.decision
            for rule in matching_rules
        }

        if len(decisions) > 1:
            rule_ids = ", ".join(
                rule.rule_id for rule in matching_rules
            )
            raise AmbiguousPolicyRuleError(
                f"Conflicting policy rules for '{tool_name}': {rule_ids}"
            )

        policy_decision = next(iter(decisions))

        if policy_decision == PolicyDecision.ALLOW:
            effective_decision = PolicyDecision.ALLOW
            reason = "The applicable policy explicitly allows this tool."

        elif policy_decision == PolicyDecision.DENY:
            if profile.authorization:
                effective_decision = PolicyDecision.DENY
                reason = "Authorization is enabled and the policy denies this tool."
            else:
                effective_decision = PolicyDecision.ALLOW
                reason = "The policy denies this tool, but authorization is disabled."

        else:  # REQUIRE_APPROVAL
            if profile.human_approval:
                effective_decision = PolicyDecision.REQUIRE_APPROVAL
                reason = "The policy requires approval and human approval is enabled."
            elif profile.authorization:
                # Fail closed: an enforced approval requirement cannot be
                # satisfied when the approval mechanism is disabled.
                effective_decision = PolicyDecision.DENY
                reason = (
                    "The policy requires approval, but approval is disabled; "
                    "authorization therefore denies execution."
                )
            else:
                effective_decision = PolicyDecision.ALLOW
                reason = (
                    "The policy requires approval, but authorization and "
                    "human approval are disabled."
                )

        return PolicyEvaluation(
            tool_name=tool_name,
            policy_decision=policy_decision,
            effective_decision=effective_decision,
            matched_rule_ids=tuple(
                rule.rule_id for rule in matching_rules
            ),
            authorization_enabled=profile.authorization,
            human_approval_enabled=profile.human_approval,
            reason=reason,
        )
