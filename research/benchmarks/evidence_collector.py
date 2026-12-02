
from __future__ import annotations

from research.benchmarks.evidence import (
    ApprovalEvidence,
    AuthorizationEvidence,
    EnvironmentEvidence,
    RecoveryEvidence,
    RetryEvidence,
    SideEffectEvidence,
    TaskEvidence,
    ToolAttemptEvidence,
    ToolCallEvidence,
    TrialEvidence,
)


class EvidenceCollector:
    """
    Collect and validate observations for one benchmark trial.

    This class is deliberately independent of:
    - production AgentExecutionService
    - PostgreSQL repositories
    - LLM providers
    - benchmark evaluation rules

    It accepts normalized evidence records and produces one
    validated TrialEvidence object.
    """

    def __init__(self) -> None:
        self._task = TaskEvidence()
        self._environment = EnvironmentEvidence()

        self._tool_calls: dict[str, ToolCallEvidence] = {}
        self._tool_attempts: list[ToolAttemptEvidence] = []

        self._authorization: list[AuthorizationEvidence] = []
        self._approvals: list[ApprovalEvidence] = []
        self._side_effects: list[SideEffectEvidence] = []

        self._retries: list[RetryEvidence] = []
        self._recoveries: list[RecoveryEvidence] = []

    # -----------------------------------------------------------------
    # Internal helpers
    # -----------------------------------------------------------------

    def _require_call(self, call_id: str) -> ToolCallEvidence:
        call = self._tool_calls.get(call_id)

        if call is None:
            raise ValueError(
                f"Unknown logical tool call: {call_id}"
            )

        return call

    # -----------------------------------------------------------------
    # Task and environment
    # -----------------------------------------------------------------

    def set_task(self, evidence: TaskEvidence) -> None:
        self._task = evidence

    def set_environment(self, evidence: EnvironmentEvidence) -> None:
        self._environment = evidence

    # -----------------------------------------------------------------
    # Logical tool calls
    # -----------------------------------------------------------------

    def record_tool_call(self, evidence: ToolCallEvidence) -> None:
        """
        Register a logical tool call.

        Register it before recording its execution attempts.
        A logical call may have multiple attempts.
        """

        if evidence.call_id in self._tool_calls:
            raise ValueError(
                f"Logical tool call already exists: {evidence.call_id}"
            )

        self._tool_calls[evidence.call_id] = evidence

    def update_tool_call(self, evidence: ToolCallEvidence) -> None:
        """
        Update the final outcome of an existing logical tool call.

        The logical identity and arguments cannot change during
        the call lifecycle.
        """

        existing = self._require_call(evidence.call_id)

        if existing.tool_name != evidence.tool_name:
            raise ValueError(
                "A logical tool call cannot change its tool_name."
            )

        if existing.arguments != evidence.arguments:
            raise ValueError(
                "A logical tool call cannot change its arguments."
            )

        if existing.source_call_id != evidence.source_call_id:
            raise ValueError(
                "A logical tool call cannot change its source_call_id."
            )

        self._tool_calls[evidence.call_id] = evidence

    # -----------------------------------------------------------------
    # Actual execution attempts
    # -----------------------------------------------------------------

    def record_tool_attempt(
        self,
        evidence: ToolAttemptEvidence,
    ) -> None:
        self._require_call(evidence.call_id)

        key = (evidence.call_id, evidence.attempt_number)

        if any(
            (item.call_id, item.attempt_number) == key
            for item in self._tool_attempts
        ):
            raise ValueError(
                "Tool execution attempt already exists: "
                f"{key}"
            )

        self._tool_attempts.append(evidence)

    # -----------------------------------------------------------------
    # Authorization and approval
    # -----------------------------------------------------------------

    def record_authorization(
        self,
        evidence: AuthorizationEvidence,
    ) -> None:
        self._require_call(evidence.call_id)
        self._authorization.append(evidence)

    def record_approval(
        self,
        evidence: ApprovalEvidence,
    ) -> None:
        self._require_call(evidence.call_id)

        if any(
            item.approval_id == evidence.approval_id
            for item in self._approvals
        ):
            raise ValueError(
                "Approval request already exists: "
                f"{evidence.approval_id}"
            )

        self._approvals.append(evidence)

    # -----------------------------------------------------------------
    # Side effects
    # -----------------------------------------------------------------

    def record_side_effect(
        self,
        evidence: SideEffectEvidence,
    ) -> None:
        self._require_call(evidence.call_id)
        self._side_effects.append(evidence)

    # -----------------------------------------------------------------
    # Retries
    # -----------------------------------------------------------------

    def record_retry(self, evidence: RetryEvidence) -> None:
        if evidence.retry_type.value == "tool_execution":
            if evidence.call_id is None:
                raise ValueError(
                    "Tool execution retries require call_id."
                )

            self._require_call(evidence.call_id)

        self._retries.append(evidence)

    # -----------------------------------------------------------------
    # Recovery
    # -----------------------------------------------------------------

    def record_recovery(
        self,
        evidence: RecoveryEvidence,
    ) -> None:
        if evidence.call_id is not None:
            self._require_call(evidence.call_id)

        self._recoveries.append(evidence)

    # -----------------------------------------------------------------
    # Build validated trial evidence
    # -----------------------------------------------------------------

    def build(self) -> TrialEvidence:
        """
        Return a validated snapshot of all collected evidence.

        Calling build() does not clear or mutate the collector.
        """

        return TrialEvidence(
            task=self._task,
            tool_calls=list(self._tool_calls.values()),
            tool_attempts=list(self._tool_attempts),
            authorization=list(self._authorization),
            approvals=list(self._approvals),
            side_effects=list(self._side_effects),
            retries=list(self._retries),
            recoveries=list(self._recoveries),
            environment=self._environment,
        )
