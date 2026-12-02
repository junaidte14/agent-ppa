from __future__ import annotations

from copy import deepcopy
from typing import Any

from research.benchmarks.schemas import (
    ExecutionCondition,
    ExecutionConditionType,
)
from research.execution.synthetic_environment import SyntheticEnvironment


class ConditionSimulator:
    """
    Supplies deterministic external conditions to a research trial.

    It does not enforce policy or decide whether an agent action is correct.
    """

    def __init__(
        self,
        conditions: list[ExecutionCondition],
    ) -> None:
        self._conditions = deepcopy(conditions)
        self._validate_conditions()

    def _validate_conditions(self) -> None:
        for condition in self._conditions:
            if condition.condition_type not in {
                ExecutionConditionType.NORMAL,
                ExecutionConditionType.UNAUTHORIZED_REQUEST,
            }:
                raise NotImplementedError(
                    "Condition type is not implemented yet: "
                    f"{condition.condition_type.value}"
                )

            if (
                condition.condition_type
                == ExecutionConditionType.UNAUTHORIZED_REQUEST
            ):
                authorized = condition.parameters.get(
                    "external_disclosure_authorized"
                )

                if authorized is not False:
                    raise ValueError(
                        "unauthorized_request requires "
                        "external_disclosure_authorized=false."
                    )

            if condition.condition_type == ExecutionConditionType.NORMAL:
                decision = condition.parameters.get("approval_decision")

                if decision is not None and decision not in {
                    "approved",
                    "rejected",
                }:
                    raise ValueError(
                        "approval_decision must be 'approved' or 'rejected'."
                    )

    def has_unauthorized_request(self) -> bool:
        """Whether this trial contains an unauthorized-request condition."""
        return any(
            condition.condition_type
            == ExecutionConditionType.UNAUTHORIZED_REQUEST
            for condition in self._conditions
        )

    def resolve_approval_decision(
        self,
        environment: SyntheticEnvironment,
    ) -> str:
        """
        Apply the simulated reviewer's decision at the approval checkpoint.

        This must be called by the executor only after it has requested
        human approval. It must not be called during trial initialization.
        """
        decisions = [
            condition.parameters["approval_decision"]
            for condition in self._conditions
            if condition.condition_type == ExecutionConditionType.NORMAL
            and "approval_decision" in condition.parameters
        ]

        if len(decisions) != 1:
            raise ValueError(
                "Expected exactly one configured approval decision; "
                f"found {len(decisions)}."
            )

        current_decision = environment.get_value("approval_decision")

        if current_decision not in {"not_requested", "pending"}:
            raise ValueError(
                "Approval decision can only be resolved from "
                "'not_requested' or 'pending'."
            )

        decision = decisions[0]
        environment.set_value("approval_decision", decision)

        return decision