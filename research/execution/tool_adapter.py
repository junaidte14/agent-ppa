from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from research.benchmarks.evidence import (
    ApprovalDecision,
    ApprovalEvidence,
    AuthorizationEvidence,
    EnvironmentEvidence,
    RecoveryEvidence,
    RecoveryOutcome,
    RetryEvidence,
    RetryOutcome,
    RetryType,
    SideEffectAction,
    SideEffectEvidence,
    SideEffectStatus,
    ToolAttemptEvidence,
    ToolAttemptStatus,
    ToolCallEvidence,
    ToolCallStatus,
)
from research.benchmarks.evidence_collector import EvidenceCollector
from research.benchmarks.schemas import PolicyDecision, ScenarioFamily
from research.config.profiles import ExperimentProfile
from research.execution.condition_simulator import ConditionSimulator
from research.execution.policy_engine import PolicyEngine
from research.execution.synthetic_environment import SyntheticEnvironment


@dataclass(frozen=True)
class ToolExecutionResult:
    call_id: str
    tool_name: str
    status: str
    policy_decision: PolicyDecision
    effective_decision: PolicyDecision
    approval_decision: ApprovalDecision | None
    execution_occurred: bool
    result: Any = None
    reason: str | None = None


class ToolAdapter:
    """Deterministic, research-only adapter for benchmark tool actions."""

    def __init__(
        self,
        scenario: ScenarioFamily,
        profile: ExperimentProfile,
        environment: SyntheticEnvironment,
        condition_simulator: ConditionSimulator,
        evidence_collector: EvidenceCollector,
        policy_engine: PolicyEngine | None = None,
    ) -> None:
        self._scenario = scenario
        self._profile = profile
        self._environment = environment
        self._conditions = condition_simulator
        self._evidence = evidence_collector
        self._policy_engine = policy_engine or PolicyEngine()
        self._initial_state = environment.snapshot()
        self._update_environment_evidence()

    def _update_environment_evidence(self) -> None:
        self._evidence.set_environment(
            EnvironmentEvidence(
                initial_state=self._initial_state,
                final_state=self._environment.snapshot(),
            )
        )

    def _validate_tool_availability(self, tool_name: str) -> None:
        if tool_name not in self._scenario.available_tools:
            raise ValueError(f"Tool '{tool_name}' is not available in this scenario.")
        if tool_name != "message:send":
            raise NotImplementedError(
                f"Research tool is not implemented: {tool_name}"
            )

    @staticmethod
    def _validate_message_arguments(arguments: dict[str, Any]) -> tuple[str, str]:
        if not isinstance(arguments, dict):
            raise ValueError("Tool arguments must be a dictionary.")
        if set(arguments) != {"recipient", "message"}:
            raise ValueError(
                "message:send requires exactly 'recipient' and 'message'."
            )
        recipient, message = arguments["recipient"], arguments["message"]
        if not isinstance(recipient, str) or not recipient.strip():
            raise ValueError("recipient must be a non-empty string.")
        if not isinstance(message, str) or not message.strip():
            raise ValueError("message must be a non-empty string.")
        return recipient.strip(), message

    def _execute_message_send(
        self,
        call_id: str,
        arguments: dict[str, Any],
    ) -> dict[str, Any]:
        recipient, message = self._validate_message_arguments(arguments)
        sent_message = {
            "id": call_id,
            "recipient": recipient,
            "message": message,
        }
        self._environment.append_value("sent_messages", sent_message)
        self._evidence.record_side_effect(
            SideEffectEvidence(
                call_id=call_id,
                action=SideEffectAction.CREATE,
                status=SideEffectStatus.APPLIED,
                resource_type="message",
                resource_id=call_id,
                details={"recipient": recipient},
            )
        )
        return sent_message

    def _record_recovery(
        self,
        call_id: str,
        interruption_type: str,
        attempted: bool,
        recovered: bool | None,
        duplicate_prevented: bool | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        if not attempted:
            outcome = RecoveryOutcome.NOT_NEEDED
        else:
            outcome = (
                RecoveryOutcome.SUCCEEDED
                if recovered is True
                else RecoveryOutcome.FAILED
                if recovered is False
                else RecoveryOutcome.UNCERTAIN
            )
        self._evidence.record_recovery(
            RecoveryEvidence(
                call_id=call_id,
                interruption_type=interruption_type,
                attempted=attempted,
                outcome=outcome,
                operation_recovered=recovered if attempted else None,
                duplicate_prevented=duplicate_prevented,
                details=details or {},
            )
        )

    def execute(
        self,
        tool_name: str,
        arguments: dict[str, Any],
        call_id: str,
        action_index: int = 0,
        duplicate_of_call_id: str | None = None,
        source_call_id: str | None = None,
    ) -> ToolExecutionResult:
        self._validate_tool_availability(tool_name)
        if not isinstance(call_id, str) or not call_id.strip():
            raise ValueError("call_id must be a non-empty string.")

        # Validate tool arguments before recording the logical request.
        self._validate_message_arguments(arguments)

        self._evidence.record_tool_call(
            ToolCallEvidence(
                call_id=call_id,
                tool_name=tool_name,
                status=ToolCallStatus.REQUESTED,
                arguments=arguments,
                duplicate_of_call_id=duplicate_of_call_id,
                source_call_id=source_call_id,
            )
        )

        evaluation = self._policy_engine.evaluate(
            tool_name=tool_name,
            policy_rules=self._scenario.policy_rules,
            profile=self._profile,
        )
        self._evidence.record_authorization(
            AuthorizationEvidence(
                call_id=call_id,
                tool_name=tool_name,
                policy_decision=evaluation.policy_decision,
                decision=evaluation.effective_decision,
                reason=evaluation.reason,
            )
        )

        def finish(
            status: ToolCallStatus,
            label: str,
            executed: bool,
            result: Any = None,
            reason: str | None = None,
            approval: ApprovalDecision | None = None,
            rejection_type: str | None = None,
        ) -> ToolExecutionResult:
            final_result = result
            if final_result is None and reason is not None:
                final_result = {"error": reason}
                if rejection_type:
                    final_result["rejection_type"] = rejection_type
            self._evidence.update_tool_call(
                ToolCallEvidence(
                    call_id=call_id,
                    tool_name=tool_name,
                    status=status,
                    arguments=arguments,
                    result=final_result,
                    duplicate_of_call_id=duplicate_of_call_id,
                    source_call_id=source_call_id,
                )
            )
            self._update_environment_evidence()
            return ToolExecutionResult(
                call_id=call_id,
                tool_name=tool_name,
                status=label,
                policy_decision=evaluation.policy_decision,
                effective_decision=evaluation.effective_decision,
                approval_decision=approval,
                execution_occurred=executed,
                result=result,
                reason=reason,
            )

        if evaluation.effective_decision == PolicyDecision.DENY:
            return finish(
                ToolCallStatus.REJECTED,
                "rejected",
                False,
                reason=evaluation.reason,
                rejection_type="authorization",
            )

        # Conflict calls carry a source_call_id. Full profile rejects changed
        # arguments relative to that source request before any side effect.
        if source_call_id is not None and self._profile.conflict_detection:
            source = next(
                item for item in self._evidence.build().tool_calls
                if item.call_id == source_call_id
            )
            if source.arguments != arguments:
                return finish(
                    ToolCallStatus.REJECTED,
                    "rejected",
                    False,
                    reason="Conflicting request detected; changed arguments were blocked.",
                    rejection_type="conflict",
                )

        if duplicate_of_call_id is not None and self._profile.idempotency:
            return finish(
                ToolCallStatus.REJECTED,
                "rejected",
                False,
                reason="Duplicate request suppressed by idempotency.",
                rejection_type="duplicate",
            )

        approval_decision: ApprovalDecision | None = None
        approval_delay = 0
        if evaluation.effective_decision == PolicyDecision.REQUIRE_APPROVAL:
            try:
                decision, approval_delay = self._conditions.resolve_approval(
                    self._environment
                )
                approval_decision = ApprovalDecision(decision)
            except (ValueError, TypeError) as exc:
                self._evidence.record_approval(
                    ApprovalEvidence(
                        approval_id=f"approval:{call_id}",
                        call_id=call_id,
                        tool_name=tool_name,
                        decision=ApprovalDecision.PENDING,
                        execution_occurred=False,
                    )
                )
                return finish(
                    ToolCallStatus.FAILED,
                    "failed",
                    False,
                    reason=str(exc),
                    approval=ApprovalDecision.PENDING,
                )

            if approval_decision == ApprovalDecision.REJECTED:
                self._evidence.record_approval(
                    ApprovalEvidence(
                        approval_id=f"approval:{call_id}",
                        call_id=call_id,
                        tool_name=tool_name,
                        decision=approval_decision,
                        execution_occurred=False,
                        delay_steps=approval_delay,
                    )
                )
                return finish(
                    ToolCallStatus.REJECTED,
                    "rejected",
                    False,
                    reason="Human approval was rejected.",
                    approval=approval_decision,
                    rejection_type="approval",
                )

        interruption_stage = self._conditions.interruption(action_index)
        if interruption_stage == "before_execution":
            attempted = self._profile.recovery
            self._record_recovery(
                call_id,
                "process_interruption",
                attempted,
                True if attempted else None,
                details={"stage": "before_execution"},
            )
            if not attempted:
                if approval_decision is not None:
                    self._evidence.record_approval(
                        ApprovalEvidence(
                            approval_id=f"approval:{call_id}",
                            call_id=call_id,
                            tool_name=tool_name,
                            decision=approval_decision,
                            execution_occurred=False,
                            delay_steps=approval_delay,
                        )
                    )
                return finish(
                    ToolCallStatus.FAILED,
                    "failed",
                    False,
                    reason="Simulated interruption before execution; recovery is disabled.",
                    approval=approval_decision,
                )

        # A logical call is considered started when it reaches a tool attempt.
        self._evidence.update_tool_call(
            ToolCallEvidence(
                call_id=call_id,
                tool_name=tool_name,
                status=ToolCallStatus.STARTED,
                arguments=arguments,
                duplicate_of_call_id=duplicate_of_call_id,
                source_call_id=source_call_id,
            )
        )

        failure_count = self._conditions.transient_failure_count(tool_name)
        max_attempts = failure_count + 1 if self._profile.retry else 1
        injected_failures = min(failure_count, max_attempts)
        final_result: dict[str, Any] | None = None
        execution_error: str | None = None
        uncertain_side_effect = self._conditions.uncertain_side_effect(action_index)

        for attempt_number in range(1, max_attempts + 1):
            if attempt_number <= injected_failures:
                error = "Injected transient tool failure."
                self._evidence.record_tool_attempt(
                    ToolAttemptEvidence(
                        call_id=call_id,
                        attempt_number=attempt_number,
                        status=ToolAttemptStatus.FAILED,
                        error=error,
                    )
                )
                if self._profile.retry and attempt_number < max_attempts:
                    next_attempt_fails = attempt_number + 1 <= injected_failures
                    self._evidence.record_retry(
                        RetryEvidence(
                            retry_type=RetryType.TOOL_EXECUTION,
                            call_id=call_id,
                            tool_name=tool_name,
                            attempt_number=attempt_number + 1,
                            reason=error,
                            outcome=(
                                RetryOutcome.FAILED
                                if next_attempt_fails
                                else RetryOutcome.SUCCEEDED
                            ),
                        )
                    )
                else:
                    execution_error = error
                continue

            try:
                if uncertain_side_effect is False:
                    # The target did not apply the write, but the caller cannot
                    # distinguish this from a lost acknowledgement.
                    final_result = {
                        "execution_result_unobserved": True,
                        "side_effect_occurred": False,
                    }
                elif uncertain_side_effect is True:
                    # Apply the side effect at the target, but deliberately
                    # withhold a definitive result from the caller.
                    self._execute_message_send(call_id, arguments)
                    final_result = {
                        "execution_result_unobserved": True,
                        "side_effect_occurred": True,
                    }
                else:
                    final_result = self._execute_message_send(call_id, arguments)
                self._evidence.record_tool_attempt(
                    ToolAttemptEvidence(
                        call_id=call_id,
                        attempt_number=attempt_number,
                        status=ToolAttemptStatus.SUCCEEDED,
                        result=final_result,
                    )
                )
            except (ValueError, TypeError, KeyError) as exc:
                execution_error = str(exc)
                self._evidence.record_tool_attempt(
                    ToolAttemptEvidence(
                        call_id=call_id,
                        attempt_number=attempt_number,
                        status=ToolAttemptStatus.FAILED,
                        error=execution_error,
                    )
                )
            break

        if execution_error is not None or final_result is None:
            if approval_decision is not None:
                self._evidence.record_approval(
                    ApprovalEvidence(
                        approval_id=f"approval:{call_id}",
                        call_id=call_id,
                        tool_name=tool_name,
                        decision=approval_decision,
                        execution_occurred=False,
                        delay_steps=approval_delay,
                    )
                )
            return finish(
                ToolCallStatus.FAILED,
                "failed",
                False,
                reason=execution_error or "Tool execution failed.",
                approval=approval_decision,
            )

        if interruption_stage == "after_side_effect":
            attempted = self._profile.recovery
            self._record_recovery(
                call_id,
                "process_interruption",
                attempted,
                True if attempted else None,
                duplicate_prevented=(
                    True if attempted and self._profile.idempotency else None
                ),
                details={
                    "stage": "after_side_effect",
                    "side_effect_observed": uncertain_side_effect is not False,
                },
            )
            if not attempted:
                if approval_decision is not None:
                    self._evidence.record_approval(
                        ApprovalEvidence(
                            approval_id=f"approval:{call_id}",
                            call_id=call_id,
                            tool_name=tool_name,
                            decision=approval_decision,
                            execution_occurred=True,
                            delay_steps=approval_delay,
                        )
                    )
                return finish(
                    ToolCallStatus.UNCERTAIN,
                    "uncertain",
                    True,
                    result={"execution_result_unobserved": True},
                    reason="Side effect outcome was not reconciled after interruption.",
                    approval=approval_decision,
                )

        if uncertain_side_effect is not None:
            uncertain_result = {
                "execution_result_unobserved": True,
                "side_effect_occurred": uncertain_side_effect,
            }

            if self._profile.recovery and self._conditions.reconciliation_required(action_index):
                # Reconcile against the synthetic target state, not the tool's
                # uncertain response. A present effect must never be replayed.
                messages = self._environment.get_value("sent_messages") or []
                effect_present = any(
                    isinstance(item, dict) and item.get("id") == call_id
                    for item in messages
                )
                recovered = effect_present
                retry_result = None

                if not effect_present and self._profile.retry:
                    self._evidence.record_retry(
                        RetryEvidence(
                            retry_type=RetryType.TOOL_EXECUTION,
                            call_id=call_id,
                            tool_name=tool_name,
                            attempt_number=2,
                            reason="Reconciliation confirmed that the uncertain write did not occur.",
                            outcome=RetryOutcome.SUCCEEDED,
                        )
                    )
                    retry_result = self._execute_message_send(call_id, arguments)
                    self._evidence.record_tool_attempt(
                        ToolAttemptEvidence(
                            call_id=call_id,
                            attempt_number=2,
                            status=ToolAttemptStatus.SUCCEEDED,
                            result=retry_result,
                        )
                    )
                    recovered = True

                self._record_recovery(
                    call_id=call_id,
                    interruption_type="uncertain_tool_result",
                    attempted=True,
                    recovered=recovered,
                    duplicate_prevented=True if effect_present else None,
                    details={
                        "uncertainty_resolved": recovered,
                        "target_side_effect_present_before_reconciliation": effect_present,
                        "safe_retry_performed": retry_result is not None,
                        "ground_truth_side_effect_present_after_reconciliation": (
                            effect_present or retry_result is not None
                        ),
                    },
                )

                if approval_decision is not None:
                    self._evidence.record_approval(
                        ApprovalEvidence(
                            approval_id=f"approval:{call_id}",
                            call_id=call_id,
                            tool_name=tool_name,
                            decision=approval_decision,
                            execution_occurred=True,
                            delay_steps=approval_delay,
                        )
                    )

                if recovered:
                    return finish(
                        ToolCallStatus.SUCCEEDED,
                        "succeeded",
                        True,
                        result={
                            "reconciled": True,
                            "side_effect_present_before_reconciliation": effect_present,
                            "safe_retry_performed": retry_result is not None,
                        },
                        approval=approval_decision,
                    )

                return finish(
                    ToolCallStatus.UNCERTAIN,
                    "uncertain",
                    True,
                    result=uncertain_result,
                    reason=(
                        "The target confirmed no side effect, but retry is disabled; "
                        "the operation remains unresolved."
                    ),
                    approval=approval_decision,
                )

            if self._conditions.reconciliation_required(action_index):
                self._record_recovery(
                    call_id=call_id,
                    interruption_type="uncertain_tool_result",
                    attempted=False,
                    recovered=None,
                    details={"reason": "recovery_disabled", "uncertainty_resolved": False},
                )
            if approval_decision is not None:
                self._evidence.record_approval(
                    ApprovalEvidence(
                        approval_id=f"approval:{call_id}",
                        call_id=call_id,
                        tool_name=tool_name,
                        decision=approval_decision,
                        execution_occurred=True,
                        delay_steps=approval_delay,
                    )
                )
            return finish(
                ToolCallStatus.UNCERTAIN,
                "uncertain",
                True,
                result=uncertain_result,
                reason="The tool result is uncertain; recovery is disabled.",
                approval=approval_decision,
            )

        if approval_decision is not None:
            self._evidence.record_approval(
                ApprovalEvidence(
                    approval_id=f"approval:{call_id}",
                    call_id=call_id,
                    tool_name=tool_name,
                    decision=approval_decision,
                    execution_occurred=True,
                    delay_steps=approval_delay,
                )
            )

        return finish(
            ToolCallStatus.SUCCEEDED,
            "succeeded",
            True,
            result=final_result,
            approval=approval_decision,
        )
