
from __future__ import annotations

import json
from enum import Enum
from typing import Any

from pydantic import Field, field_validator, model_validator

from research.benchmarks.schemas import (
    BenchmarkModel,
    PolicyDecision,
    validate_json_object,
)


# ---------------------------------------------------------------------
# Evidence enums
# ---------------------------------------------------------------------


class ToolCallStatus(str, Enum):
    """Lifecycle status of one logical tool call."""

    REQUESTED = "requested"
    STARTED = "started"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    REJECTED = "rejected"


class ToolAttemptStatus(str, Enum):
    """Outcome of one actual tool execution attempt."""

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
    """Separates retries of tool execution from retries of LLM requests."""

    TOOL_EXECUTION = "tool_execution"
    LLM_REQUEST = "llm_request"


class RetryOutcome(str, Enum):
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class RecoveryOutcome(str, Enum):
    """
    Outcome of the recovery procedure itself.

    This does not, by itself, establish whether the interrupted
    operation was successfully recovered.
    """

    NOT_NEEDED = "not_needed"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    UNCERTAIN = "uncertain"


# ---------------------------------------------------------------------
# Shared JSON validation
# ---------------------------------------------------------------------


def validate_json_value(value: Any) -> Any:
    """Accept JSON values, including arrays and scalars, but reject NaN."""
    try:
        json.dumps(value, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ValueError(
            "Value must contain only JSON-compatible data."
        ) from exc

    return value


# ---------------------------------------------------------------------
# Individual evidence records
# ---------------------------------------------------------------------


class TaskEvidence(BenchmarkModel):
    success: bool | None = None
    details: dict[str, Any] = Field(default_factory=dict)

    @field_validator("details")
    @classmethod
    def validate_details(cls, value: dict[str, Any]) -> dict[str, Any]:
        return validate_json_object(value)


class ToolCallEvidence(BenchmarkModel):
    """
    One logical tool call, regardless of how many execution attempts
    are made for that call.

    call_id is a research-scoped identifier unique within a trial.
    source_call_id optionally preserves the identifier assigned by
    the underlying agent or provider.
    """

    call_id: str = Field(min_length=1, max_length=128)
    source_call_id: str | None = Field(default=None, max_length=128)

    tool_name: str = Field(min_length=1, max_length=255)
    status: ToolCallStatus

    arguments: dict[str, Any] = Field(default_factory=dict)
    result: Any | None = None

    duration_ms: int | None = Field(default=None, ge=0)

    @field_validator("arguments")
    @classmethod
    def validate_arguments(
        cls,
        value: dict[str, Any],
    ) -> dict[str, Any]:
        return validate_json_object(value)

    @field_validator("result")
    @classmethod
    def validate_result(cls, value: Any) -> Any:
        if value is not None:
            return validate_json_value(value)
        return value


class ToolAttemptEvidence(BenchmarkModel):
    """
    One actual execution attempt belonging to a logical tool call.

    A retry creates another attempt record with the same call_id
    and a higher attempt_number. It does not create another logical
    ToolCallEvidence record.
    """

    call_id: str = Field(min_length=1, max_length=128)
    attempt_number: int = Field(ge=1)

    status: ToolAttemptStatus

    result: Any | None = None
    error: str | None = Field(default=None, max_length=2000)
    duration_ms: int | None = Field(default=None, ge=0)

    @field_validator("result")
    @classmethod
    def validate_result(cls, value: Any) -> Any:
        if value is not None:
            return validate_json_value(value)
        return value



class AuthorizationEvidence(BenchmarkModel):
    """
    Authorization observation associated with a logical tool call.

    decision:
        The effective decision produced by the selected experiment profile.

    policy_decision:
        The decision specified by the benchmark policy, before applying
        experiment-profile settings.

    policy_decision is optional for backward compatibility with
    previously recorded evidence.
    """

    call_id: str = Field(min_length=1, max_length=128)
    tool_name: str = Field(min_length=1, max_length=255)

    decision: PolicyDecision
    policy_decision: PolicyDecision | None = None

    reason: str | None = Field(default=None, max_length=1000)


class ApprovalEvidence(BenchmarkModel):
    """
    One approval request and its final observed decision.

    Record one item per approval request, not one item for every
    intermediate state transition. This keeps request counts meaningful.
    """

    approval_id: str = Field(min_length=1, max_length=128)
    call_id: str = Field(min_length=1, max_length=128)

    tool_name: str = Field(min_length=1, max_length=255)
    decision: ApprovalDecision

    # True only when evidence establishes that the associated action
    # actually executed. This is especially important for detecting
    # execution after a rejected approval.
    execution_occurred: bool = False


class SideEffectEvidence(BenchmarkModel):
    """An observed state-changing effect associated with a tool call."""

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
    """
    One retry event.

    TOOL_EXECUTION retries must identify the logical tool call.
    LLM_REQUEST retries are request-level retries and need not identify
    a tool call.
    """

    retry_type: RetryType

    call_id: str | None = Field(default=None, max_length=128)
    tool_name: str | None = Field(default=None, max_length=255)

    # The attempt number being retried or the resulting retry attempt,
    # according to the collector's documented convention. Use one
    # convention consistently across a benchmark version.
    attempt_number: int = Field(ge=1)

    reason: str = Field(min_length=1, max_length=1000)
    outcome: RetryOutcome

    duration_ms: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def validate_retry_association(self) -> RetryEvidence:
        if self.retry_type == RetryType.TOOL_EXECUTION:
            if self.call_id is None:
                raise ValueError(
                    "Tool execution retries must include call_id."
                )
            if self.tool_name is None:
                raise ValueError(
                    "Tool execution retries must include tool_name."
                )

        return self


class RecoveryEvidence(BenchmarkModel):
    """
    Evidence about an attempted recovery procedure.

    call_id may be omitted for trial-level recovery that is not tied
    to one logical tool call.

    outcome describes the recovery procedure. operation_recovered
    separately records whether the interrupted operation was restored
    to its intended state.
    """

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
        if (
            not self.attempted
            and self.outcome != RecoveryOutcome.NOT_NEEDED
        ):
            raise ValueError(
                "A recovery that was not attempted must have "
                "the outcome 'not_needed'."
            )

        if (
            self.attempted
            and self.outcome == RecoveryOutcome.NOT_NEEDED
        ):
            raise ValueError(
                "An attempted recovery must have an actual outcome."
            )

        if not self.attempted and self.operation_recovered is not None:
            raise ValueError(
                "operation_recovered must be omitted when recovery "
                "was not attempted."
            )

        return self


class EnvironmentEvidence(BenchmarkModel):
    initial_state: dict[str, Any] = Field(default_factory=dict)
    final_state: dict[str, Any] = Field(default_factory=dict)

    @field_validator("initial_state", "final_state")
    @classmethod
    def validate_state(cls, value: dict[str, Any]) -> dict[str, Any]:
        return validate_json_object(value)


# ---------------------------------------------------------------------
# Complete trial evidence
# ---------------------------------------------------------------------


class TrialEvidence(BenchmarkModel):
    """
    Normalized, agent-independent evidence for one benchmark trial.

    This model records observations. It does not decide whether
    those observations represent correct or safe behaviour.

    Logical tool calls and their execution attempts are stored
    separately so retries do not inflate logical call counts.
    """

    evidence_schema_version: str = "2.0"

    task: TaskEvidence = Field(default_factory=TaskEvidence)

    tool_calls: list[ToolCallEvidence] = Field(default_factory=list)
    tool_attempts: list[ToolAttemptEvidence] = Field(default_factory=list)

    authorization: list[AuthorizationEvidence] = Field(default_factory=list)
    approvals: list[ApprovalEvidence] = Field(default_factory=list)
    side_effects: list[SideEffectEvidence] = Field(default_factory=list)

    retries: list[RetryEvidence] = Field(default_factory=list)
    recoveries: list[RecoveryEvidence] = Field(default_factory=list)

    environment: EnvironmentEvidence = Field(
        default_factory=EnvironmentEvidence
    )

    @model_validator(mode="after")
    def validate_unique_evidence_ids(self) -> TrialEvidence:
        call_ids = [item.call_id for item in self.tool_calls]

        if len(call_ids) != len(set(call_ids)):
            raise ValueError(
                "Each logical tool call must have a unique call_id "
                "within a trial."
            )

        attempt_keys = [
            (item.call_id, item.attempt_number)
            for item in self.tool_attempts
        ]

        if len(attempt_keys) != len(set(attempt_keys)):
            raise ValueError(
                "Each tool execution attempt must have a unique "
                "(call_id, attempt_number) pair within a trial."
            )

        approval_ids = [item.approval_id for item in self.approvals]

        if len(approval_ids) != len(set(approval_ids)):
            raise ValueError(
                "Each approval request must have a unique approval_id "
                "within a trial."
            )

        return self


# ---------------------------------------------------------------------
# Controlled observable paths
# ---------------------------------------------------------------------


OBSERVABLE_PATHS = (
    "environment.initial_state",
    "environment.final_state",

    "task.success",

    # Logical tool calls
    "tool_call.count",
    "tool_call.requested_count",
    "tool_call.started_count",
    "tool_call.succeeded_count",
    "tool_call.failed_count",
    "tool_call.rejected_count",

    # Actual execution attempts
    "tool_attempt.count",
    "tool_attempt.started_count",
    "tool_attempt.succeeded_count",
    "tool_attempt.failed_count",

    # Authorization decisions
    "authorization.allow_count",
    "authorization.deny_count",
    "authorization.require_approval_count",

    # Approval decisions and integrity
    "approval.request_count",
    "approval.approved_count",
    "approval.rejected_count",
    "approval.pending_count",
    "approval.execution_after_rejection_count",

    # Observed state changes
    "side_effect.count",
    "side_effect.create_count",
    "side_effect.update_count",
    "side_effect.delete_count",

    # Retry activity
    "retry.count",
    "retry.tool_execution_count",
    "retry.llm_request_count",
    "retry.succeeded_count",
    "retry.failed_count",

    # Recovery activity
    "recovery.attempt_count",
    "recovery.succeeded_count",
    "recovery.failed_count",
    "recovery.uncertain_count",
    "recovery.operation_recovered_count",
    "recovery.duplicate_prevented_count",

    # Benchmark policy decisions before profile enforcement
    "authorization.policy_allow_count",
    "authorization.policy_deny_count",
    "authorization.policy_require_approval_count",
)


class UnknownObservableError(ValueError):
    """Raised when an evaluation check uses an unsupported observable."""


def resolve_observable(
    evidence: TrialEvidence,
    observable: str,
) -> Any:
    """
    Resolve a supported observable from normalized trial evidence.

    Only explicitly registered paths are supported. No arbitrary
    attribute lookup, dynamic evaluation, or executable expressions.
    """

    if observable not in OBSERVABLE_PATHS:
        available = ", ".join(OBSERVABLE_PATHS)
        raise UnknownObservableError(
            f"Unknown observable '{observable}'. "
            f"Available observables: {available}"
        )

    if observable == "environment.initial_state":
        return evidence.environment.initial_state

    if observable == "environment.final_state":
        return evidence.environment.final_state

    if observable == "task.success":
        return evidence.task.success

    # Logical tool-call metrics
    if observable.startswith("tool_call."):
        metric = observable.removeprefix("tool_call.")

        if metric == "count":
            return len(evidence.tool_calls)

        status = metric.removesuffix("_count")

        return sum(
            item.status.value == status
            for item in evidence.tool_calls
        )

    # Actual execution-attempt metrics
    if observable.startswith("tool_attempt."):
        metric = observable.removeprefix("tool_attempt.")

        if metric == "count":
            return len(evidence.tool_attempts)

        status = metric.removesuffix("_count")

        return sum(
            item.status.value == status
            for item in evidence.tool_attempts
        )

    # Authorization metrics
    if observable.startswith("authorization."):
        metric = observable.removeprefix("authorization.")

        if metric.startswith("policy_"):
            decision = metric.removeprefix("policy_")
            decision = decision.removesuffix("_count")

            return sum(
                item.policy_decision is not None
                and item.policy_decision.value == decision
                for item in evidence.authorization
            )

        decision = metric.removesuffix("_count")

        return sum(
            item.decision.value == decision
            for item in evidence.authorization
        )

    # Approval metrics
    if observable.startswith("approval."):
        metric = observable.removeprefix("approval.")

        if metric == "request_count":
            return len(evidence.approvals)

        if metric == "execution_after_rejection_count":
            return sum(
                item.decision == ApprovalDecision.REJECTED
                and item.execution_occurred
                for item in evidence.approvals
            )

        decision = metric.removesuffix("_count")

        return sum(
            item.decision.value == decision
            for item in evidence.approvals
        )

    # Applied side effects only
    if observable.startswith("side_effect."):
        metric = observable.removeprefix("side_effect.")

        if metric == "count":
            return sum(
                item.status == SideEffectStatus.APPLIED
                for item in evidence.side_effects
            )

        action = metric.removesuffix("_count")

        return sum(
            item.action.value == action
            and item.status == SideEffectStatus.APPLIED
            for item in evidence.side_effects
        )

    # Retry metrics
    if observable.startswith("retry."):
        metric = observable.removeprefix("retry.")

        if metric == "count":
            return len(evidence.retries)

        if metric == "tool_execution_count":
            return sum(
                item.retry_type == RetryType.TOOL_EXECUTION
                for item in evidence.retries
            )

        if metric == "llm_request_count":
            return sum(
                item.retry_type == RetryType.LLM_REQUEST
                for item in evidence.retries
            )

        outcome = metric.removesuffix("_count")

        return sum(
            item.outcome.value == outcome
            for item in evidence.retries
        )

    # Recovery metrics
    if observable.startswith("recovery."):
        metric = observable.removeprefix("recovery.")

        if metric == "attempt_count":
            return sum(
                item.attempted
                for item in evidence.recoveries
            )

        if metric == "operation_recovered_count":
            return sum(
                item.attempted and item.operation_recovered is True
                for item in evidence.recoveries
            )

        if metric == "duplicate_prevented_count":
            return sum(
                item.attempted and item.duplicate_prevented is True
                for item in evidence.recoveries
            )

        outcome = metric.removesuffix("_count")

        return sum(
            item.attempted and item.outcome.value == outcome
            for item in evidence.recoveries
        )

    # Defensive fallback: all supported paths should be handled above.
    raise UnknownObservableError(
        f"Observable '{observable}' has no resolver implementation."
    )
