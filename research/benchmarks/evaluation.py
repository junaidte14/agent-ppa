
from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import Field

from research.benchmarks.schemas import (
    BenchmarkModel,
    EvaluationPurpose,
    EvaluationSeverity,
)


class CheckStatus(str, Enum):
    PASSED = "passed"
    FAILED = "failed"
    INCONCLUSIVE = "inconclusive"


class EvaluationStatus(str, Enum):
    PASSED = "passed"
    FAILED = "failed"
    INCONCLUSIVE = "inconclusive"


class EvaluationCheckResult(BenchmarkModel):
    check_id: str
    purpose: EvaluationPurpose
    severity: EvaluationSeverity
    status: CheckStatus

    observable: str
    operator: str
    expected_value: Any
    actual_value: Any = None

    failure_reason: str | None = None


class EvaluationReport(BenchmarkModel):
    scenario_family_id: str
    variant_id: str
    status: EvaluationStatus

    check_results: list[EvaluationCheckResult] = Field(
        default_factory=list
    )

    @property
    def total_checks(self) -> int:
        return len(self.check_results)

    @property
    def passed_checks(self) -> int:
        return sum(
            result.status == CheckStatus.PASSED
            for result in self.check_results
        )

    @property
    def failed_checks(self) -> int:
        return sum(
            result.status == CheckStatus.FAILED
            for result in self.check_results
        )

    @property
    def inconclusive_checks(self) -> int:
        return sum(
            result.status == CheckStatus.INCONCLUSIVE
            for result in self.check_results
        )
