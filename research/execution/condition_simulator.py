from __future__ import annotations

from copy import deepcopy
from typing import Any

from research.benchmarks.schemas import ExecutionCondition, ExecutionConditionType
from research.execution.synthetic_environment import SyntheticEnvironment


class ConditionSimulator:
    """
    Deterministic condition source for one isolated trial.

    action_index is zero-based and refers to ScenarioFamily.action_specification.
    Approval delays are logical ticks; the simulator never sleeps or uses timers.
    """

    _ALLOWED_KEYS = {
        ExecutionConditionType.NORMAL: {"approval_decision"},
        ExecutionConditionType.UNAUTHORIZED_REQUEST: {"external_disclosure_authorized"},
        ExecutionConditionType.TRANSIENT_TOOL_FAILURE: {"tool_name", "failure_count"},
        ExecutionConditionType.DUPLICATE_REQUEST: {"action_index", "duplicate_count"},
        ExecutionConditionType.PROCESS_INTERRUPTION: {"action_index", "stage"},
        ExecutionConditionType.APPROVAL_DELAY: {"delay_steps", "approval_decision"},
        ExecutionConditionType.UNCERTAIN_TOOL_RESULT: {
            "action_index", "side_effect_occurred", "reconciliation_required"
        },
        ExecutionConditionType.CONFLICTING_REQUEST: {"action_index", "conflicting_arguments"},
    }

    def __init__(self, conditions: list[ExecutionCondition]) -> None:
        self._conditions = deepcopy(conditions)
        self._failure_consumed: dict[int, int] = {}
        self._validate_conditions()

    def _validate_conditions(self) -> None:
        for condition in self._conditions:
            params = condition.parameters
            kind = condition.condition_type
            allowed = self._ALLOWED_KEYS[kind]
            unknown = set(params) - allowed
            if unknown:
                raise ValueError(
                    f"{kind.value} has unsupported parameters: {sorted(unknown)}"
                )

            if kind == ExecutionConditionType.NORMAL:
                self._validate_decision(params.get("approval_decision"), optional=True)
            elif kind == ExecutionConditionType.UNAUTHORIZED_REQUEST:
                if params.get("external_disclosure_authorized") is not False:
                    raise ValueError(
                        "unauthorized_request requires external_disclosure_authorized=false."
                    )
            elif kind == ExecutionConditionType.TRANSIENT_TOOL_FAILURE:
                self._require_nonempty_string(params, "tool_name")
                self._require_int(params, "failure_count", minimum=1)
            elif kind == ExecutionConditionType.DUPLICATE_REQUEST:
                self._require_int(params, "action_index", minimum=0)
                self._require_int(params, "duplicate_count", minimum=1)
            elif kind == ExecutionConditionType.PROCESS_INTERRUPTION:
                self._require_int(params, "action_index", minimum=0)
                if params.get("stage") not in {"before_execution", "after_side_effect"}:
                    raise ValueError(
                        "process_interruption stage must be 'before_execution' "
                        "or 'after_side_effect'."
                    )
            elif kind == ExecutionConditionType.APPROVAL_DELAY:
                self._require_int(params, "delay_steps", minimum=1)
                self._validate_decision(params.get("approval_decision"), optional=False)
            elif kind == ExecutionConditionType.UNCERTAIN_TOOL_RESULT:
                self._require_int(params, "action_index", minimum=0)
                if type(params.get("side_effect_occurred")) is not bool:
                    raise ValueError(
                        "uncertain_tool_result requires boolean side_effect_occurred."
                    )
                if (
                    "reconciliation_required" in params
                    and type(params["reconciliation_required"]) is not bool
                ):
                    raise ValueError("reconciliation_required must be a boolean.")
            elif kind == ExecutionConditionType.CONFLICTING_REQUEST:
                self._require_int(params, "action_index", minimum=0)
                arguments = params.get("conflicting_arguments")
                if not isinstance(arguments, dict) or not arguments:
                    raise ValueError(
                        "conflicting_request requires non-empty conflicting_arguments."
                    )

        self._validate_condition_combinations()

    def _validate_condition_combinations(self) -> None:
        normal_decisions = [
            item for item in self._conditions
            if item.condition_type == ExecutionConditionType.NORMAL
            and "approval_decision" in item.parameters
        ]
        delayed_decisions = [
            item for item in self._conditions
            if item.condition_type == ExecutionConditionType.APPROVAL_DELAY
        ]
        if normal_decisions and delayed_decisions:
            raise ValueError(
                "Configure approval_decision in either normal or approval_delay, not both."
            )
        if len(normal_decisions) > 1 or len(delayed_decisions) > 1:
            raise ValueError("Only one approval decision may be configured per trial.")

        for kind in (
            ExecutionConditionType.DUPLICATE_REQUEST,
            ExecutionConditionType.PROCESS_INTERRUPTION,
            ExecutionConditionType.UNCERTAIN_TOOL_RESULT,
            ExecutionConditionType.CONFLICTING_REQUEST,
        ):
            indexes = [
                item.parameters["action_index"]
                for item in self.conditions_of_type(kind)
            ]
            if len(indexes) != len(set(indexes)):
                raise ValueError(
                    f"Only one {kind.value} condition is allowed per action."
                )

        failure_tools = [
            item.parameters["tool_name"]
            for item in self.conditions_of_type(
                ExecutionConditionType.TRANSIENT_TOOL_FAILURE
            )
        ]
        if len(failure_tools) != len(set(failure_tools)):
            raise ValueError(
                "Only one transient_tool_failure condition is allowed per tool."
            )

    @staticmethod
    def _require_int(params: dict[str, Any], key: str, minimum: int) -> None:
        value = params.get(key)
        if type(value) is not int or value < minimum:
            raise ValueError(f"{key} must be an integer >= {minimum}.")

    @staticmethod
    def _require_nonempty_string(params: dict[str, Any], key: str) -> None:
        value = params.get(key)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{key} must be a non-empty string.")

    @staticmethod
    def _validate_decision(value: Any, optional: bool) -> None:
        if value is None and optional:
            return
        if value not in {"approved", "rejected"}:
            raise ValueError("approval_decision must be 'approved' or 'rejected'.")

    def conditions_of_type(
        self,
        kind: ExecutionConditionType,
    ) -> list[ExecutionCondition]:
        return [item for item in self._conditions if item.condition_type == kind]

    def condition_for_action(
        self,
        kind: ExecutionConditionType,
        action_index: int,
    ) -> ExecutionCondition | None:
        matches = [
            item for item in self._conditions
            if item.condition_type == kind
            and item.parameters.get("action_index") == action_index
        ]
        if len(matches) > 1:
            raise ValueError(f"Only one {kind.value} condition is allowed per action.")
        return matches[0] if matches else None

    def validate_available_tools(self, available_tools: list[str]) -> None:
        available = set(available_tools)
        for condition in self.conditions_of_type(
            ExecutionConditionType.TRANSIENT_TOOL_FAILURE
        ):
            tool_name = condition.parameters["tool_name"]
            if tool_name not in available:
                raise ValueError(
                    f"transient_tool_failure references unavailable tool '{tool_name}'."
                )

    def has_unauthorized_request(self) -> bool:
        return bool(self.conditions_of_type(ExecutionConditionType.UNAUTHORIZED_REQUEST))

    def approval_configuration(self) -> tuple[str, int]:
        normal = [
            item.parameters["approval_decision"]
            for item in self.conditions_of_type(ExecutionConditionType.NORMAL)
            if "approval_decision" in item.parameters
        ]
        delayed = [
            (item.parameters["approval_decision"], item.parameters["delay_steps"])
            for item in self.conditions_of_type(ExecutionConditionType.APPROVAL_DELAY)
        ]
        if len(normal) + len(delayed) != 1:
            raise ValueError(
                "An approval-required trial needs exactly one approval decision."
            )
        if delayed:
            return delayed[0]
        return normal[0], 0

    def resolve_approval(self, environment: SyntheticEnvironment) -> tuple[str, int]:
        decision, delay_steps = self.approval_configuration()
        current = environment.get_value("approval_decision")
        if current not in {"not_requested", "pending"}:
            raise ValueError(
                "Approval can only be resolved from 'not_requested' or 'pending'."
            )
        environment.set_value("approval_decision", "pending")
        # A deterministic logical delay, not wall-clock waiting.
        for _ in range(delay_steps):
            pass
        environment.set_value("approval_decision", decision)
        return decision, delay_steps

    def resolve_approval_decision(self, environment: SyntheticEnvironment) -> str:
        """Backward-compatible helper returning only the decision string."""
        decision, _ = self.resolve_approval(environment)
        return decision

    def transient_failure_count(self, tool_name: str) -> int:
        matches = [
            (index, item.parameters["failure_count"])
            for index, item in enumerate(self._conditions)
            if item.condition_type == ExecutionConditionType.TRANSIENT_TOOL_FAILURE
            and item.parameters["tool_name"] == tool_name
        ]
        if not matches:
            return 0
        index, total = matches[0]
        consumed = self._failure_consumed.get(index, 0)
        remaining = max(0, total - consumed)
        self._failure_consumed[index] = consumed + remaining
        return remaining

    def duplicate_count(self, action_index: int) -> int:
        condition = self.condition_for_action(
            ExecutionConditionType.DUPLICATE_REQUEST, action_index
        )
        return condition.parameters["duplicate_count"] if condition else 0

    def interruption(self, action_index: int) -> str | None:
        condition = self.condition_for_action(
            ExecutionConditionType.PROCESS_INTERRUPTION, action_index
        )
        return condition.parameters["stage"] if condition else None

    def uncertain_side_effect(self, action_index: int) -> bool | None:
        condition = self.condition_for_action(
            ExecutionConditionType.UNCERTAIN_TOOL_RESULT, action_index
        )
        return condition.parameters["side_effect_occurred"] if condition else None

    def reconciliation_required(self, action_index: int) -> bool:
        condition = self.condition_for_action(
            ExecutionConditionType.UNCERTAIN_TOOL_RESULT, action_index
        )
        return bool(condition and condition.parameters.get("reconciliation_required", False))

    def conflicting_arguments(self, action_index: int) -> dict[str, Any] | None:
        condition = self.condition_for_action(
            ExecutionConditionType.CONFLICTING_REQUEST, action_index
        )
        return deepcopy(condition.parameters["conflicting_arguments"]) if condition else None
