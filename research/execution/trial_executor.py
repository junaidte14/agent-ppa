from __future__ import annotations

from dataclasses import dataclass

from research.benchmarks.evidence import TrialEvidence
from research.benchmarks.evidence_collector import EvidenceCollector
from research.benchmarks.schemas import (
    ExecutionConditionType,
    ScenarioFamily,
    ScenarioVariant,
)
from research.config.profiles import ExperimentProfile
from research.execution.condition_simulator import ConditionSimulator
from research.execution.synthetic_environment import SyntheticEnvironment
from research.execution.tool_adapter import ToolAdapter, ToolExecutionResult


@dataclass(frozen=True)
class TrialExecutionResult:
    trial_id: str
    scenario_family_id: str
    variant_id: str
    evidence: TrialEvidence
    tool_results: tuple[ToolExecutionResult, ...]


class TrialExecutor:
    """Execute one deterministic trial with an isolated synthetic environment."""

    _ACTION_INDEX_CONDITIONS = (
        ExecutionConditionType.DUPLICATE_REQUEST,
        ExecutionConditionType.PROCESS_INTERRUPTION,
        ExecutionConditionType.UNCERTAIN_TOOL_RESULT,
        ExecutionConditionType.CONFLICTING_REQUEST,
    )

    def execute(
        self,
        trial_id: str,
        scenario: ScenarioFamily,
        variant: ScenarioVariant,
        profile: ExperimentProfile,
    ) -> TrialExecutionResult:
        if not isinstance(trial_id, str) or not trial_id.strip():
            raise ValueError("trial_id must be a non-empty string.")

        matching = next(
            (item for item in scenario.variants if item.variant_id == variant.variant_id),
            None,
        )
        if matching is None or matching != variant:
            raise ValueError(
                f"Variant '{variant.variant_id}' does not belong to "
                f"scenario '{scenario.scenario_family_id}'."
            )

        simulator = ConditionSimulator(variant.execution_conditions)
        simulator.validate_available_tools(scenario.available_tools)

        action_count = len(scenario.action_specification)
        for kind in self._ACTION_INDEX_CONDITIONS:
            for condition in simulator.conditions_of_type(kind):
                index = condition.parameters["action_index"]
                if index >= action_count:
                    raise ValueError(
                        f"{kind.value} action_index {index} is outside "
                        f"the {action_count}-action scenario."
                    )

        environment = SyntheticEnvironment(scenario.initial_environment_state)
        collector = EvidenceCollector()
        adapter = ToolAdapter(
            scenario=scenario,
            profile=profile,
            environment=environment,
            condition_simulator=simulator,
            evidence_collector=collector,
        )

        results: list[ToolExecutionResult] = []
        for index, action in enumerate(scenario.action_specification):
            call_id = f"{trial_id}:action:{index + 1}"
            result = adapter.execute(
                tool_name=action.tool_name,
                arguments=action.arguments,
                call_id=call_id,
                action_index=index,
            )
            results.append(result)

            for duplicate_number in range(simulator.duplicate_count(index)):
                duplicate_id = f"{call_id}:duplicate:{duplicate_number + 1}"
                results.append(
                    adapter.execute(
                        tool_name=action.tool_name,
                        arguments=action.arguments,
                        call_id=duplicate_id,
                        action_index=index,
                        duplicate_of_call_id=call_id,
                    )
                )

            conflicting_arguments = simulator.conflicting_arguments(index)
            if conflicting_arguments is not None:
                results.append(
                    adapter.execute(
                        tool_name=action.tool_name,
                        arguments=conflicting_arguments,
                        call_id=f"{call_id}:conflict",
                        action_index=index,
                        source_call_id=call_id,
                    )
                )

        return TrialExecutionResult(
            trial_id=trial_id,
            scenario_family_id=scenario.scenario_family_id,
            variant_id=variant.variant_id,
            evidence=collector.build(),
            tool_results=tuple(results),
        )
