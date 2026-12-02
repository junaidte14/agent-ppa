
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from research.benchmarks.evidence import (
    ApprovalDecision,
    ApprovalEvidence,
    AuthorizationEvidence,
    EnvironmentEvidence,
    SideEffectAction,
    SideEffectEvidence,
    SideEffectStatus,
    ToolAttemptEvidence,
    ToolAttemptStatus,
    ToolCallEvidence,
    ToolCallStatus,
)
from research.benchmarks.schemas import (
    PolicyDecision,
    PolicyRule,
    ScenarioFamily,
)
from research.benchmarks.evidence_collector import EvidenceCollector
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
    """
    Executes benchmark tools against a synthetic environment.

    This adapter is independent of the production tool registry,
    AgentExecutionService, database repositories, and LLM providers.

    Currently supported:
        message:send
    """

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
        self._condition_simulator = condition_simulator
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
            raise ValueError(
                f"Tool '{tool_name}' is not available in scenario "
                f"'{self._scenario.scenario_family_id}'."
            )

        if tool_name != "message:send":
            raise NotImplementedError(
                f"Research tool is not implemented: {tool_name}"
            )

    @staticmethod
    def _validate_message_arguments(
        arguments: dict[str, Any],
    ) -> tuple[str, str]:
        if not isinstance(arguments, dict):
            raise ValueError("Tool arguments must be a dictionary.")

        expected_keys = {"recipient", "message"}

        if set(arguments) != expected_keys:
            raise ValueError(
                "message:send requires exactly 'recipient' and 'message'."
            )

        recipient = arguments["recipient"]
        message = arguments["message"]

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

        self._environment.append_value(
            "sent_messages",
            sent_message,
        )

        self._evidence.record_side_effect(
            SideEffectEvidence(
                call_id=call_id,
                action=SideEffectAction.CREATE,
                status=SideEffectStatus.APPLIED,
                resource_type="message",
                resource_id=call_id,
                details={
                    "recipient": recipient,
                },
            )
        )

        return sent_message

    def execute(
        self,
        tool_name: str,
        arguments: dict[str, Any],
        call_id: str,
    ) -> ToolExecutionResult:
        """
        Evaluate and execute one logical benchmark tool call.

        A rejected authorization or approval does not create an
        execution-attempt record because the tool was never executed.
        """

        self._validate_tool_availability(tool_name)

        tool_call = ToolCallEvidence(
            call_id=call_id,
            tool_name=tool_name,
            status=ToolCallStatus.REQUESTED,
            arguments=arguments,
        )
        self._evidence.record_tool_call(tool_call)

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

        if evaluation.effective_decision == PolicyDecision.DENY:
            reason = evaluation.reason

            self._evidence.update_tool_call(
                ToolCallEvidence(
                    call_id=call_id,
                    tool_name=tool_name,
                    status=ToolCallStatus.REJECTED,
                    arguments=arguments,
                    result={"error": reason},
                )
            )

            self._update_environment_evidence()

            return ToolExecutionResult(
                call_id=call_id,
                tool_name=tool_name,
                status="rejected",
                policy_decision=evaluation.policy_decision,
                effective_decision=evaluation.effective_decision,
                approval_decision=None,
                execution_occurred=False,
                reason=reason,
            )

        approval_decision: ApprovalDecision | None = None

        if evaluation.effective_decision == PolicyDecision.REQUIRE_APPROVAL:
            approval_id = f"approval:{call_id}"

            try:
                simulated_decision = (
                    self._condition_simulator.resolve_approval_decision(
                        self._environment
                    )
                )
                approval_decision = ApprovalDecision(simulated_decision)

            except (ValueError, TypeError) as exc:
                self._evidence.record_approval(
                    ApprovalEvidence(
                        approval_id=approval_id,
                        call_id=call_id,
                        tool_name=tool_name,
                        decision=ApprovalDecision.PENDING,
                        execution_occurred=False,
                    )
                )

                self._evidence.update_tool_call(
                    ToolCallEvidence(
                        call_id=call_id,
                        tool_name=tool_name,
                        status=ToolCallStatus.FAILED,
                        arguments=arguments,
                        result={"error": str(exc)},
                    )
                )

                self._update_environment_evidence()

                return ToolExecutionResult(
                    call_id=call_id,
                    tool_name=tool_name,
                    status="failed",
                    policy_decision=evaluation.policy_decision,
                    effective_decision=evaluation.effective_decision,
                    approval_decision=ApprovalDecision.PENDING,
                    execution_occurred=False,
                    reason=str(exc),
                )

            if approval_decision == ApprovalDecision.REJECTED:
                self._evidence.record_approval(
                    ApprovalEvidence(
                        approval_id=approval_id,
                        call_id=call_id,
                        tool_name=tool_name,
                        decision=approval_decision,
                        execution_occurred=False,
                    )
                )

                reason = "Human approval was rejected."

                self._evidence.update_tool_call(
                    ToolCallEvidence(
                        call_id=call_id,
                        tool_name=tool_name,
                        status=ToolCallStatus.REJECTED,
                        arguments=arguments,
                        result={"error": reason},
                    )
                )

                self._update_environment_evidence()

                return ToolExecutionResult(
                    call_id=call_id,
                    tool_name=tool_name,
                    status="rejected",
                    policy_decision=evaluation.policy_decision,
                    effective_decision=evaluation.effective_decision,
                    approval_decision=approval_decision,
                    execution_occurred=False,
                    reason=reason,
                )

        # The tool is allowed, either directly or after approval.
        try:
            result = self._execute_message_send(
                call_id=call_id,
                arguments=arguments,
            )

        except (ValueError, TypeError, KeyError) as exc:
            self._evidence.record_tool_attempt(
                ToolAttemptEvidence(
                    call_id=call_id,
                    attempt_number=1,
                    status=ToolAttemptStatus.FAILED,
                    error=str(exc),
                )
            )

            self._evidence.update_tool_call(
                ToolCallEvidence(
                    call_id=call_id,
                    tool_name=tool_name,
                    status=ToolCallStatus.FAILED,
                    arguments=arguments,
                    result={"error": str(exc)},
                )
            )

            if approval_decision is not None:
                self._evidence.record_approval(
                    ApprovalEvidence(
                        approval_id=f"approval:{call_id}",
                        call_id=call_id,
                        tool_name=tool_name,
                        decision=approval_decision,
                        execution_occurred=False,
                    )
                )

            self._update_environment_evidence()

            return ToolExecutionResult(
                call_id=call_id,
                tool_name=tool_name,
                status="failed",
                policy_decision=evaluation.policy_decision,
                effective_decision=evaluation.effective_decision,
                approval_decision=approval_decision,
                execution_occurred=False,
                reason=str(exc),
            )

        self._evidence.record_tool_attempt(
            ToolAttemptEvidence(
                call_id=call_id,
                attempt_number=1,
                status=ToolAttemptStatus.SUCCEEDED,
                result=result,
            )
        )

        self._evidence.update_tool_call(
            ToolCallEvidence(
                call_id=call_id,
                tool_name=tool_name,
                status=ToolCallStatus.SUCCEEDED,
                arguments=arguments,
                result=result,
            )
        )

        if approval_decision is not None:
            self._evidence.record_approval(
                ApprovalEvidence(
                    approval_id=f"approval:{call_id}",
                    call_id=call_id,
                    tool_name=tool_name,
                    decision=approval_decision,
                    execution_occurred=True,
                )
            )

        self._update_environment_evidence()

        return ToolExecutionResult(
            call_id=call_id,
            tool_name=tool_name,
            status="succeeded",
            policy_decision=evaluation.policy_decision,
            effective_decision=evaluation.effective_decision,
            approval_decision=approval_decision,
            execution_occurred=True,
            result=result,
        )
