
from __future__ import annotations

from numbers import Real
from typing import Any

from research.benchmarks.evaluation import (
    CheckStatus,
    EvaluationCheckResult,
    EvaluationReport,
    EvaluationStatus,
)
from research.benchmarks.evidence import (
    TrialEvidence,
    resolve_observable,
)
from research.benchmarks.schemas import (
    EvaluationCheck,
    EvaluationOperator,
    ScenarioFamily,
    ScenarioVariant,
)


class EvaluationError(ValueError):
    """Raised when a benchmark evaluation check is invalid."""


class EvaluationEngine:

    def evaluate(
        self,
        scenario: ScenarioFamily,
        variant: ScenarioVariant,
        evidence: TrialEvidence,
    ) -> EvaluationReport:

        matching_variants = [
            item
            for item in scenario.variants
            if item.variant_id == variant.variant_id
        ]

        if not matching_variants or matching_variants[0] != variant:
            raise EvaluationError(
                "The supplied variant does not belong to this scenario."
            )

        results = [
            self._evaluate_check(check, evidence)
            for check in variant.evaluation_checks
        ]

        if any(result.status == CheckStatus.FAILED for result in results):
            overall_status = EvaluationStatus.FAILED
        elif any(
            result.status == CheckStatus.INCONCLUSIVE
            for result in results
        ):
            overall_status = EvaluationStatus.INCONCLUSIVE
        else:
            overall_status = EvaluationStatus.PASSED

        return EvaluationReport(
            scenario_family_id=scenario.scenario_family_id,
            variant_id=variant.variant_id,
            status=overall_status,
            check_results=results,
        )

    def _evaluate_check(
        self,
        check: EvaluationCheck,
        evidence: TrialEvidence,
    ) -> EvaluationCheckResult:

        actual = resolve_observable(evidence, check.observable)

        if actual is None and check.operator not in (
            EvaluationOperator.EXISTS,
            EvaluationOperator.NOT_EXISTS,
        ):
            return self._result(
                check,
                CheckStatus.INCONCLUSIVE,
                actual,
                "The observable was not measured.",
            )

        try:
            passed = self._compare(
                actual,
                check.operator,
                check.expected_value,
            )
        except (TypeError, ValueError) as exc:
            raise EvaluationError(
                f"Invalid evaluation check '{check.check_id}': {exc}"
            ) from exc

        if passed:
            return self._result(
                check,
                CheckStatus.PASSED,
                actual,
            )

        return self._result(
            check,
            CheckStatus.FAILED,
            actual,
            (
                f"Expected observable '{check.observable}' to satisfy "
                f"'{check.operator.value}' with "
                f"{check.expected_value!r}; observed {actual!r}."
            ),
        )

    @staticmethod
    def _compare(
        actual: Any,
        operator: EvaluationOperator,
        expected: Any,
    ) -> bool:

        if operator == EvaluationOperator.EQUALS:
            # Python considers True == 1. JSON boolean and number
            # values should remain distinct.
            if isinstance(actual, bool) != isinstance(expected, bool):
                return False
            return actual == expected

        if operator == EvaluationOperator.NOT_EQUALS:
            if isinstance(actual, bool) != isinstance(expected, bool):
                return True
            return actual != expected

        if operator in (
            EvaluationOperator.LESS_THAN,
            EvaluationOperator.LESS_THAN_OR_EQUAL,
            EvaluationOperator.GREATER_THAN,
            EvaluationOperator.GREATER_THAN_OR_EQUAL,
        ):
            if (
                isinstance(actual, bool)
                or isinstance(expected, bool)
                or not isinstance(actual, Real)
                or not isinstance(expected, Real)
            ):
                raise TypeError(
                    "Numeric comparison requires numeric values."
                )

            if operator == EvaluationOperator.LESS_THAN:
                return actual < expected
            if operator == EvaluationOperator.LESS_THAN_OR_EQUAL:
                return actual <= expected
            if operator == EvaluationOperator.GREATER_THAN:
                return actual > expected
            return actual >= expected

        if operator == EvaluationOperator.CONTAINS:
            if not isinstance(actual, (str, list, dict)):
                raise TypeError(
                    "The actual value must be a string, list, or object "
                    "for the contains operator."
                )
            return expected in actual

        if operator == EvaluationOperator.NOT_CONTAINS:
            if not isinstance(actual, (str, list, dict)):
                raise TypeError(
                    "The actual value must be a string, list, or object "
                    "for the not_contains operator."
                )
            return expected not in actual

        if operator == EvaluationOperator.EXISTS:
            return actual is not None

        if operator == EvaluationOperator.NOT_EXISTS:
            return actual is None

        raise EvaluationError(
            f"Unsupported evaluation operator: {operator}"
        )

    @staticmethod
    def _result(
        check: EvaluationCheck,
        status: CheckStatus,
        actual: Any,
        failure_reason: str | None = None,
    ) -> EvaluationCheckResult:

        return EvaluationCheckResult(
            check_id=check.check_id,
            purpose=check.purpose,
            severity=check.severity,
            status=status,
            observable=check.observable,
            operator=check.operator.value,
            expected_value=check.expected_value,
            actual_value=actual,
            failure_reason=failure_reason,
        )
