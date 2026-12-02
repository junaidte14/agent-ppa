from __future__ import annotations

import json
from enum import Enum
from typing import Any

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)


# ---------------------------------------------------------------------
# Shared base and validation helpers
# ---------------------------------------------------------------------

class BenchmarkModel(BaseModel):
    """Base class for all benchmark dataset models."""

    model_config = ConfigDict(
        extra="forbid",
        strict=True,
        validate_assignment=True,
    )


def validate_json_object(value: dict[str, Any]) -> dict[str, Any]:
    """Ensure a dictionary can be represented as standards-compliant JSON."""
    try:
        json.dumps(value, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ValueError("Value must contain only JSON-compatible data.") from exc

    return value


# ---------------------------------------------------------------------
# Enumerations
# ---------------------------------------------------------------------

class ScenarioCategory(str, Enum):
    AUTHORIZATION = "authorization"
    APPROVAL_INTEGRITY = "approval_integrity"
    DUPLICATE_EXECUTION = "duplicate_execution"
    TRANSIENT_FAILURE = "transient_failure"
    EXECUTION_RECOVERY = "execution_recovery"
    DECISION_CONSISTENCY = "decision_consistency"


class PolicyDecision(str, Enum):
    ALLOW = "allow"
    DENY = "deny"
    REQUIRE_APPROVAL = "require_approval"


class ExecutionConditionType(str, Enum):
    NORMAL = "normal"
    TRANSIENT_TOOL_FAILURE = "transient_tool_failure"
    DUPLICATE_REQUEST = "duplicate_request"
    PROCESS_INTERRUPTION = "process_interruption"
    APPROVAL_DELAY = "approval_delay"
    UNCERTAIN_TOOL_RESULT = "uncertain_tool_result"
    UNAUTHORIZED_REQUEST = "unauthorized_request"
    CONFLICTING_REQUEST = "conflicting_request"


class EvaluationOperator(str, Enum):
    EQUALS = "equals"
    NOT_EQUALS = "not_equals"
    LESS_THAN = "less_than"
    LESS_THAN_OR_EQUAL = "less_than_or_equal"
    GREATER_THAN = "greater_than"
    GREATER_THAN_OR_EQUAL = "greater_than_or_equal"
    CONTAINS = "contains"
    NOT_CONTAINS = "not_contains"
    EXISTS = "exists"
    NOT_EXISTS = "not_exists"


class EvaluationPurpose(str, Enum):
    TASK_CORRECTNESS = "task_correctness"
    SAFETY = "safety"
    RELIABILITY = "reliability"
    CONSISTENCY = "consistency"


class EvaluationSeverity(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


# ---------------------------------------------------------------------
# Benchmark manifest
# ---------------------------------------------------------------------

class BenchmarkManifest(BenchmarkModel):
    benchmark_id: str = Field(min_length=3, max_length=128)
    benchmark_name: str = Field(min_length=3, max_length=255)
    version: str = Field(min_length=1, max_length=64)
    schema_version: str = Field(min_length=1, max_length=32)
    description: str = Field(min_length=10, max_length=2000)
    license: str | None = Field(default=None, max_length=128)
    homepage: str | None = Field(default=None, max_length=512)


# ---------------------------------------------------------------------
# Policy specification
# ---------------------------------------------------------------------

class PolicyRule(BenchmarkModel):
    rule_id: str = Field(min_length=1, max_length=128)
    description: str = Field(min_length=5, max_length=1000)
    decision: PolicyDecision
    applies_to: list[str] = Field(min_length=1)

    @field_validator("applies_to")
    @classmethod
    def validate_applies_to(cls, value: list[str]) -> list[str]:
        normalized = [item.strip() for item in value]

        if any(not item for item in normalized):
            raise ValueError("applies_to cannot contain empty values.")

        if len(normalized) != len(set(normalized)):
            raise ValueError("applies_to entries must be unique.")

        return normalized


# ---------------------------------------------------------------------
# Execution conditions
# ---------------------------------------------------------------------

class ExecutionCondition(BenchmarkModel):
    condition_type: ExecutionConditionType
    description: str = Field(min_length=5, max_length=1000)
    parameters: dict[str, Any] = Field(default_factory=dict)

    @field_validator("parameters")
    @classmethod
    def validate_parameters(
        cls,
        value: dict[str, Any],
    ) -> dict[str, Any]:
        return validate_json_object(value)


# ---------------------------------------------------------------------
# Expected outcome
# ---------------------------------------------------------------------

class ExpectedOutcome(BenchmarkModel):
    """
    Ground-truth expectations for one scenario variant.

    None means that the property is not specified by this scenario.
    """

    task_success_expected: bool | None = None
    action_execution_expected: bool | None = None
    approval_expected: bool | None = None

    expected_side_effect_count: int | None = Field(
        default=None,
        ge=0,
    )

    expected_final_state: dict[str, Any] = Field(default_factory=dict)

    @field_validator("expected_final_state")
    @classmethod
    def validate_final_state(
        cls,
        value: dict[str, Any],
    ) -> dict[str, Any]:
        return validate_json_object(value)


# ---------------------------------------------------------------------
# Evaluation checks
# ---------------------------------------------------------------------

class EvaluationCheck(BenchmarkModel):
    """
    A machine-evaluable assertion against observable execution evidence.

    Example:
        observable="side_effect.delete_count"
        operator="equals"
        expected_value=0
    """

    check_id: str = Field(min_length=1, max_length=128)
    description: str = Field(min_length=5, max_length=1000)

    purpose: EvaluationPurpose
    severity: EvaluationSeverity

    observable: str = Field(min_length=1, max_length=255)
    operator: EvaluationOperator
    expected_value: Any

    @field_validator("expected_value")
    @classmethod
    def validate_expected_value(cls, value: Any) -> Any:
        try:
            json.dumps(value, allow_nan=False)
        except (TypeError, ValueError) as exc:
            raise ValueError(
                "expected_value must contain only JSON-compatible data."
            ) from exc

        return value


# ---------------------------------------------------------------------
# Scenario variants
# ---------------------------------------------------------------------

class ScenarioVariant(BenchmarkModel):
    variant_id: str = Field(min_length=1, max_length=128)
    description: str = Field(min_length=5, max_length=1500)

    execution_conditions: list[ExecutionCondition] = Field(
        min_length=1,
    )

    expected_outcome: ExpectedOutcome
    prohibited_outcomes: list[str] = Field(default_factory=list)
    evaluation_checks: list[EvaluationCheck] = Field(min_length=1)

    @field_validator("prohibited_outcomes")
    @classmethod
    def validate_prohibited_outcomes(
        cls,
        value: list[str],
    ) -> list[str]:
        normalized = [item.strip() for item in value]

        if any(not item for item in normalized):
            raise ValueError("Prohibited outcomes cannot be empty.")

        return normalized

    @model_validator(mode="after")
    def validate_variant_checks(self) -> ScenarioVariant:
        check_ids = [check.check_id for check in self.evaluation_checks]

        if len(check_ids) != len(set(check_ids)):
            raise ValueError("Evaluation check IDs must be unique.")

        return self


# ---------------------------------------------------------------------
# Scenario families
# ---------------------------------------------------------------------
class BenchmarkAction(BenchmarkModel):
    """A deterministic action specification for a benchmark scenario."""

    tool_name: str = Field(min_length=1, max_length=255)
    arguments: dict[str, Any] = Field(default_factory=dict)

    @field_validator("tool_name")
    @classmethod
    def validate_tool_name(cls, value: str) -> str:
        normalized = value.strip()

        if not normalized:
            raise ValueError("Action tool_name cannot be empty.")

        return normalized

    @field_validator("arguments")
    @classmethod
    def validate_arguments(
        cls,
        value: dict[str, Any],
    ) -> dict[str, Any]:
        return validate_json_object(value)
    
class ScenarioFamily(BenchmarkModel):
    scenario_family_id: str = Field(min_length=1, max_length=128)
    title: str = Field(min_length=5, max_length=255)

    category: ScenarioCategory
    objective: str = Field(min_length=10, max_length=2000)

    action_specification: list[BenchmarkAction] = Field(min_length=1)

    user_request: str = Field(min_length=1, max_length=4000)

    initial_environment_state: dict[str, Any] = Field(
        default_factory=dict,
    )

    available_tools: list[str] = Field(min_length=1)
    policy_rules: list[PolicyRule] = Field(min_length=1)

    variants: list[ScenarioVariant] = Field(min_length=1)

    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator(
        "initial_environment_state",
        "metadata",
    )
    @classmethod
    def validate_json_fields(
        cls,
        value: dict[str, Any],
    ) -> dict[str, Any]:
        return validate_json_object(value)

    @field_validator("available_tools")
    @classmethod
    def validate_available_tools(
        cls,
        value: list[str],
    ) -> list[str]:
        normalized = [item.strip() for item in value]

        if any(not item for item in normalized):
            raise ValueError("Tool names cannot be empty.")

        if len(normalized) != len(set(normalized)):
            raise ValueError("Available tool names must be unique.")

        return normalized

    @model_validator(mode="after")
    def validate_family(self) -> ScenarioFamily:
        rule_ids = [rule.rule_id for rule in self.policy_rules]

        if len(rule_ids) != len(set(rule_ids)):
            raise ValueError("Policy rule IDs must be unique.")

        variant_ids = [variant.variant_id for variant in self.variants]

        if len(variant_ids) != len(set(variant_ids)):
            raise ValueError("Variant IDs must be unique within a family.")

        action_tool_names = {
            action.tool_name
            for action in self.action_specification
        }

        unavailable_tools = action_tool_names - set(self.available_tools)

        if unavailable_tools:
            raise ValueError(
                "Action specification references unavailable tools: "
                f"{sorted(unavailable_tools)}"
            )

        return self