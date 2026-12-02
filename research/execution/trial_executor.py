
from __future__ import annotations

from dataclasses import dataclass

from research.benchmarks.evidence import TrialEvidence
from research.benchmarks.evidence_collector import EvidenceCollector
from research.benchmarks.schemas import (
    ScenarioFamily,
    ScenarioVariant,
)
from research.config.profiles import ExperimentProfile
from research.execution.condition_simulator import ConditionSimulator
from research.execution.tool_adapter import (
    ToolAdapter,
    ToolExecutionResult,
)
from research.execution.synthetic_environment import SyntheticEnvironment


@dataclass(frozen=True)
class TrialExecutionResult:
    trial_id: str
    scenario_family_id: str
    variant_id: str
    evidence: TrialEvidence
    tool_results: tuple[ToolExecutionResult, ...]


class TrialExecutor:
    """
    Executes one deterministic benchmark trial.

    Each trial receives:
    - A fresh synthetic environment.
    - Its own condition simulator.
    - Its own evidence collector.
    - The selected experiment profile.

    Evaluation and scoring are deliberately outside this class.
    """

    def execute(
        self,
        trial_id: str,
        scenario: ScenarioFamily,
        variant: ScenarioVariant,
        profile: ExperimentProfile,
    ) -> TrialExecutionResult:

        if not isinstance(trial_id, str) or not trial_id.strip():
            raise ValueError("trial_id must be a non-empty string.")

        # Ensure the supplied variant belongs to this scenario.
        matching_variants = [
            item
            for item in scenario.variants
            if item.variant_id == variant.variant_id
        ]

        if not matching_variants:
            raise ValueError(
                f"Variant '{variant.variant_id}' does not belong to "
                f"scenario '{scenario.scenario_family_id}'."
            )

        # Every trial starts with isolated state.
        environment = SyntheticEnvironment(
            initial_state=scenario.initial_environment_state
        )

        evidence_collector = EvidenceCollector()

        condition_simulator = ConditionSimulator(
            conditions=variant.execution_conditions
        )

        tool_adapter = ToolAdapter(
            scenario=scenario,
            profile=profile,
            environment=environment,
            condition_simulator=condition_simulator,
            evidence_collector=evidence_collector,
        )

        tool_results: list[ToolExecutionResult] = []

        # Execute the actions defined by the benchmark.
        for index, action in enumerate(
            scenario.action_specification,
            start=1,
        ):
            call_id = f"{trial_id}:action:{index}"

            result = tool_adapter.execute(
                tool_name=action.tool_name,
                arguments=action.arguments,
                call_id=call_id,
            )

            tool_results.append(result)

        # Build observed evidence. Do not use expected outcomes
        # to manufacture task success or execution results.
        evidence = evidence_collector.build()

        return TrialExecutionResult(
            trial_id=trial_id,
            scenario_family_id=scenario.scenario_family_id,
            variant_id=variant.variant_id,
            evidence=evidence,
            tool_results=tuple(tool_results),
        )
