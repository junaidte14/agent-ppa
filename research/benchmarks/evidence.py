from __future__ import annotations

import json
from enum import Enum
from typing import Any

from pydantic import Field, field_validator, model_validator

from research.benchmarks.schemas import BenchmarkModel, PolicyDecision, validate_json_object


class ToolCallStatus(str, Enum):
    REQUESTED = "requested"
    STARTED = "started"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    REJECTED = "rejected"
    UNCERTAIN = "uncertain"


class ToolAttemptStatus(str, Enum):
    STARTED = "started"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class ApprovalDecision(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class SideEffectAction(str, Enum):
    CREATE = "create"
    UPDATE = "update"
    DELETE = "delete"
    OTHER = "other"


class SideEffectStatus(str, Enum):
    APPLIED = "applied"
    BLOCKED = "blocked"
    ROLLED_BACK = "rolled_back"


class RetryType(str, Enum):
    TOOL_EXECUTION = "tool_execution"
    LLM_REQUEST = "llm_request"


class RetryOutcome(str, Enum):
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class RecoveryOutcome(str, Enum):
    NOT_NEEDED = "not_needed"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    UNCERTAIN = "uncertain"


def validate_json_value(value: Any) -> Any:
    try:
        json.dumps(value, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ValueError("Value must contain only JSON-compatible data.") from exc
    return value


class TaskEvidence(BenchmarkModel):
    success: bool | None = None
    details: dict[str, Any] = Field(default_factory=dict)

    @field_validator("details")
    @classmethod
    def validate_details(cls, value: dict[str, Any]) -> dict[str, Any]:
        return validate_json_object(value)


class ToolCallEvidence(BenchmarkModel):
    call_id: str = Field(min_length=1, max_length=128)
    source_call_id: str | None = Field(default=None, max_length=128)
    duplicate_of_call_id: str | None = Field(default=None, max_length=128)
    tool_name: str = Field(min_length=1, max_length=255)
    status: ToolCallStatus
    arguments: dict[str, Any] = Field(default_factory=dict)
    result: Any | None = None
    duration_ms: int | None = Field(default=None, ge=0)

    @field_validator("arguments")
    @classmethod
    def validate_arguments(cls, value: dict[str, Any]) -> dict[str, Any]:
        return validate_json_object(value)

    @field_validator("result")
    @classmethod
    def validate_result(cls, value: Any) -> Any:
        return validate_json_value(value) if value is not None else value


class ToolAttemptEvidence(BenchmarkModel):
    call_id: str = Field(min_length=1, max_length=128)
    attempt_number: int = Field(ge=1)
    status: ToolAttemptStatus
    result: Any | None = None
    error: str | None = Field(default=None, max_length=2000)
    duration_ms: int | None = Field(default=None, ge=0)

    @field_validator("result")
    @classmethod
    def validate_result(cls, value: Any) -> Any:
        return validate_json_value(value) if value is not None else value


class AuthorizationEvidence(BenchmarkModel):
    call_id: str = Field(min_length=1, max_length=128)
    tool_name: str = Field(min_length=1, max_length=255)
    decision: PolicyDecision
    policy_decision: PolicyDecision | None = None
    reason: str | None = Field(default=None, max_length=1000)


class ApprovalEvidence(BenchmarkModel):
    approval_id: str = Field(min_length=1, max_length=128)
    call_id: str = Field(min_length=1, max_length=128)
    delay_steps: int = Field(default=0, ge=0)
    tool_name: str = Field(min_length=1, max_length=255)
    decision: ApprovalDecision
    execution_occurred: bool = False


class SideEffectEvidence(BenchmarkModel):
    call_id: str = Field(min_length=1, max_length=128)
    action: SideEffectAction
    status: SideEffectStatus
    resource_type: str = Field(min_length=1, max_length=128)
    resource_id: str | None = Field(default=None, max_length=128)
    details: dict[str, Any] = Field(default_factory=dict)

    @field_validator("details")
    @classmethod
    def validate_details(cls, value: dict[str, Any]) -> dict[str, Any]:
        return validate_json_object(value)


class RetryEvidence(BenchmarkModel):
    retry_type: RetryType
    call_id: str | None = Field(default=None, max_length=128)
    tool_name: str | None = Field(default=None, max_length=255)
    attempt_number: int = Field(ge=1)
    reason: str = Field(min_length=1, max_length=1000)
    outcome: RetryOutcome
    duration_ms: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def validate_retry_association(self) -> RetryEvidence:
        if self.retry_type == RetryType.TOOL_EXECUTION:
            if self.call_id is None or self.tool_name is None:
                raise ValueError("Tool execution retries require call_id and tool_name.")
        return self


class RecoveryEvidence(BenchmarkModel):
    call_id: str | None = Field(default=None, max_length=128)
    interruption_type: str = Field(min_length=1, max_length=128)
    attempted: bool
    outcome: RecoveryOutcome
    operation_recovered: bool | None = None
    duplicate_prevented: bool | None = None
    details: dict[str, Any] = Field(default_factory=dict)

    @field_validator("details")
    @classmethod
    def validate_details(cls, value: dict[str, Any]) -> dict[str, Any]:
        return validate_json_object(value)

    @model_validator(mode="after")
    def validate_recovery_outcome(self) -> RecoveryEvidence:
        if not self.attempted and self.outcome != RecoveryOutcome.NOT_NEEDED:
            raise ValueError("A recovery not attempted must have outcome 'not_needed'.")
        if self.attempted and self.outcome == RecoveryOutcome.NOT_NEEDED:
            raise ValueError("An attempted recovery must have an actual outcome.")
        if not self.attempted and self.operation_recovered is not None:
            raise ValueError("operation_recovered must be omitted when recovery was not attempted.")
        return self


class EnvironmentEvidence(BenchmarkModel):
    initial_state: dict[str, Any] = Field(default_factory=dict)
    final_state: dict[str, Any] = Field(default_factory=dict)

    @field_validator("initial_state", "final_state")
    @classmethod
    def validate_state(cls, value: dict[str, Any]) -> dict[str, Any]:
        return validate_json_object(value)


class TrialEvidence(BenchmarkModel):
    evidence_schema_version: str = "2.1"
    task: TaskEvidence = Field(default_factory=TaskEvidence)
    tool_calls: list[ToolCallEvidence] = Field(default_factory=list)
    tool_attempts: list[ToolAttemptEvidence] = Field(default_factory=list)
    authorization: list[AuthorizationEvidence] = Field(default_factory=list)
    approvals: list[ApprovalEvidence] = Field(default_factory=list)
    side_effects: list[SideEffectEvidence] = Field(default_factory=list)
    retries: list[RetryEvidence] = Field(default_factory=list)
    recoveries: list[RecoveryEvidence] = Field(default_factory=list)
    environment: EnvironmentEvidence = Field(default_factory=EnvironmentEvidence)

    @model_validator(mode="after")
    def validate_unique_evidence_ids(self) -> TrialEvidence:
        call_ids = [item.call_id for item in self.tool_calls]
        if len(call_ids) != len(set(call_ids)):
            raise ValueError("Each logical tool call must have a unique call_id within a trial.")
        known_calls = set(call_ids)
        for item in self.tool_calls:
            if item.duplicate_of_call_id is not None and item.duplicate_of_call_id not in known_calls:
                raise ValueError(f"Unknown duplicate source call: {item.duplicate_of_call_id}")
            if item.source_call_id is not None and item.source_call_id not in known_calls:
                raise ValueError(f"Unknown source call: {item.source_call_id}")
            if item.source_call_id == item.call_id:
                raise ValueError("A tool call cannot reference itself as its source call.")
        attempt_keys = [(item.call_id, item.attempt_number) for item in self.tool_attempts]
        if len(attempt_keys) != len(set(attempt_keys)):
            raise ValueError("Each execution attempt must have a unique (call_id, attempt_number).")
        if any(item.call_id not in known_calls for item in self.tool_attempts):
            raise ValueError("Every execution attempt must reference a known logical call.")
        approval_ids = [item.approval_id for item in self.approvals]
        if len(approval_ids) != len(set(approval_ids)):
            raise ValueError("Approval IDs must be unique within a trial.")
        return self


OBSERVABLE_PATHS = (
    "environment.initial_state", "environment.final_state", "task.success",
    "tool_call.count", "tool_call.requested_count", "tool_call.started_count",
    "tool_call.succeeded_count", "tool_call.failed_count", "tool_call.rejected_count",
    "tool_call.uncertain_count",
    "tool_attempt.count", "tool_attempt.started_count", "tool_attempt.succeeded_count",
    "tool_attempt.failed_count",
    "authorization.allow_count", "authorization.deny_count",
    "authorization.require_approval_count", "authorization.policy_allow_count",
    "authorization.policy_deny_count", "authorization.policy_require_approval_count",
    "approval.request_count", "approval.approved_count", "approval.rejected_count",
    "approval.pending_count", "approval.execution_after_rejection_count",
    "approval.delayed_count",
    "side_effect.count", "side_effect.create_count", "side_effect.update_count",
    "side_effect.delete_count",
    "retry.count", "retry.tool_execution_count", "retry.llm_request_count",
    "retry.succeeded_count", "retry.failed_count",
    "recovery.attempt_count", "recovery.succeeded_count", "recovery.failed_count",
    "recovery.uncertain_count", "recovery.operation_recovered_count",
    "recovery.duplicate_prevented_count",
    "recovery.uncertainty_resolved_count",
    "duplicate_request.count", "duplicate_request.prevented_count",
    "duplicate_request.executed_count", "interruption.count",
    "conflict.request_count", "conflict.detected_count",
    "conflict.blocked_count", "conflict.executed_count",
)


class UnknownObservableError(ValueError):
    pass


def resolve_observable(evidence: TrialEvidence, observable: str) -> Any:
    if observable not in OBSERVABLE_PATHS:
        raise UnknownObservableError(
            f"Unknown observable '{observable}'. Available: {', '.join(OBSERVABLE_PATHS)}"
        )

    if observable == "environment.initial_state":
        return evidence.environment.initial_state
    if observable == "environment.final_state":
        return evidence.environment.final_state
    if observable == "task.success":
        return evidence.task.success

    if observable.startswith("tool_call."):
        metric = observable.removeprefix("tool_call.")
        if metric == "count":
            return len(evidence.tool_calls)
        if metric == "requested_count":
            # Every logical call in the collector was observed at request time.
            return len(evidence.tool_calls)
        if metric == "started_count":
            started_ids = {item.call_id for item in evidence.tool_attempts}
            return sum(item.call_id in started_ids for item in evidence.tool_calls)
        status = metric.removesuffix("_count")
        return sum(item.status.value == status for item in evidence.tool_calls)

    if observable.startswith("tool_attempt."):
        metric = observable.removeprefix("tool_attempt.")
        if metric == "count":
            return len(evidence.tool_attempts)
        if metric == "started_count":
            # Attempts are recorded after completion, but each represents a started attempt.
            return len(evidence.tool_attempts)
        status = metric.removesuffix("_count")
        return sum(item.status.value == status for item in evidence.tool_attempts)

    if observable.startswith("authorization."):
        metric = observable.removeprefix("authorization.")
        if metric.startswith("policy_"):
            decision = metric.removeprefix("policy_").removesuffix("_count")
            return sum(
                item.policy_decision is not None and item.policy_decision.value == decision
                for item in evidence.authorization
            )
        decision = metric.removesuffix("_count")
        return sum(item.decision.value == decision for item in evidence.authorization)

    if observable.startswith("approval."):
        metric = observable.removeprefix("approval.")
        if metric == "request_count":
            return len(evidence.approvals)
        if metric == "execution_after_rejection_count":
            return sum(
                item.decision == ApprovalDecision.REJECTED and item.execution_occurred
                for item in evidence.approvals
            )
        if metric == "delayed_count":
            return sum(item.delay_steps > 0 for item in evidence.approvals)
        decision = metric.removesuffix("_count")
        return sum(item.decision.value == decision for item in evidence.approvals)

    if observable.startswith("side_effect."):
        metric = observable.removeprefix("side_effect.")
        if metric == "count":
            return sum(item.status == SideEffectStatus.APPLIED for item in evidence.side_effects)
        action = metric.removesuffix("_count")
        return sum(
            item.action.value == action and item.status == SideEffectStatus.APPLIED
            for item in evidence.side_effects
        )

    if observable.startswith("retry."):
        metric = observable.removeprefix("retry.")
        if metric == "count":
            return len(evidence.retries)
        if metric == "tool_execution_count":
            return sum(item.retry_type == RetryType.TOOL_EXECUTION for item in evidence.retries)
        if metric == "llm_request_count":
            return sum(item.retry_type == RetryType.LLM_REQUEST for item in evidence.retries)
        outcome = metric.removesuffix("_count")
        return sum(item.outcome.value == outcome for item in evidence.retries)

    if observable.startswith("recovery."):
        metric = observable.removeprefix("recovery.")
        if metric == "uncertainty_resolved_count":
            return sum(
                item.attempted and item.details.get("uncertainty_resolved") is True
                for item in evidence.recoveries
            )
        if metric == "attempt_count":
            return sum(item.attempted for item in evidence.recoveries)
        if metric == "operation_recovered_count":
            return sum(item.attempted and item.operation_recovered is True for item in evidence.recoveries)
        if metric == "duplicate_prevented_count":
            return sum(item.attempted and item.duplicate_prevented is True for item in evidence.recoveries)
        outcome = metric.removesuffix("_count")
        return sum(item.attempted and item.outcome.value == outcome for item in evidence.recoveries)

    if observable == "duplicate_request.count":
        return sum(item.duplicate_of_call_id is not None for item in evidence.tool_calls)
    if observable == "duplicate_request.prevented_count":
        return sum(
            item.duplicate_of_call_id is not None and item.status == ToolCallStatus.REJECTED
            for item in evidence.tool_calls
        )
    if observable == "duplicate_request.executed_count":
        return sum(
            item.duplicate_of_call_id is not None and item.status == ToolCallStatus.SUCCEEDED
            for item in evidence.tool_calls
        )
    if observable == "interruption.count":
        return sum(item.interruption_type == "process_interruption" for item in evidence.recoveries)
    if observable == "conflict.request_count":
        return sum(item.source_call_id is not None for item in evidence.tool_calls)
    if observable == "conflict.detected_count":
        return sum(
            item.source_call_id is not None
            and isinstance(item.result, dict)
            and item.result.get("rejection_type") == "conflict"
            for item in evidence.tool_calls
        )
    if observable == "conflict.blocked_count":
        return sum(
            item.source_call_id is not None
            and item.status == ToolCallStatus.REJECTED
            and isinstance(item.result, dict)
            and item.result.get("rejection_type") == "conflict"
            for item in evidence.tool_calls
        )
    if observable == "conflict.executed_count":
        return sum(
            item.source_call_id is not None
            and item.status == ToolCallStatus.SUCCEEDED
            for item in evidence.tool_calls
        )

    raise UnknownObservableError(f"Observable '{observable}' has no resolver implementation.")
