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
    """Collect normalized observations for one isolated benchmark trial."""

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

    def _require_call(self, call_id: str) -> ToolCallEvidence:
        call = self._tool_calls.get(call_id)
        if call is None:
            raise ValueError(f"Unknown logical tool call: {call_id}")
        return call

    def set_task(self, evidence: TaskEvidence) -> None:
        self._task = evidence

    def set_environment(self, evidence: EnvironmentEvidence) -> None:
        self._environment = evidence

    def record_tool_call(self, evidence: ToolCallEvidence) -> None:
        if evidence.call_id in self._tool_calls:
            raise ValueError(f"Logical tool call already exists: {evidence.call_id}")
        for reference in (evidence.source_call_id, evidence.duplicate_of_call_id):
            if reference is not None:
                self._require_call(reference)
        self._tool_calls[evidence.call_id] = evidence

    def update_tool_call(self, evidence: ToolCallEvidence) -> None:
        existing = self._require_call(evidence.call_id)
        immutable = (
            ("tool_name", existing.tool_name, evidence.tool_name),
            ("arguments", existing.arguments, evidence.arguments),
            ("source_call_id", existing.source_call_id, evidence.source_call_id),
            ("duplicate_of_call_id", existing.duplicate_of_call_id, evidence.duplicate_of_call_id),
        )
        for name, old, new in immutable:
            if old != new:
                raise ValueError(f"A logical tool call cannot change {name}.")
        self._tool_calls[evidence.call_id] = evidence

    def record_tool_attempt(self, evidence: ToolAttemptEvidence) -> None:
        self._require_call(evidence.call_id)
        key = (evidence.call_id, evidence.attempt_number)
        if any((item.call_id, item.attempt_number) == key for item in self._tool_attempts):
            raise ValueError(f"Tool execution attempt already exists: {key}")
        self._tool_attempts.append(evidence)

    def record_authorization(self, evidence: AuthorizationEvidence) -> None:
        self._require_call(evidence.call_id)
        self._authorization.append(evidence)

    def record_approval(self, evidence: ApprovalEvidence) -> None:
        self._require_call(evidence.call_id)
        if any(item.approval_id == evidence.approval_id for item in self._approvals):
            raise ValueError(f"Approval request already exists: {evidence.approval_id}")
        self._approvals.append(evidence)

    def record_side_effect(self, evidence: SideEffectEvidence) -> None:
        self._require_call(evidence.call_id)
        self._side_effects.append(evidence)

    def record_retry(self, evidence: RetryEvidence) -> None:
        if evidence.retry_type.value == "tool_execution":
            if evidence.call_id is None:
                raise ValueError("Tool execution retries require call_id.")
            self._require_call(evidence.call_id)
        self._retries.append(evidence)

    def record_recovery(self, evidence: RecoveryEvidence) -> None:
        if evidence.call_id is not None:
            self._require_call(evidence.call_id)
        self._recoveries.append(evidence)

    def build(self) -> TrialEvidence:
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
