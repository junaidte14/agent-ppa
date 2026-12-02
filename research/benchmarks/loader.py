
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import ValidationError
from research.benchmarks.evidence import OBSERVABLE_PATHS
from research.benchmarks.schemas import BenchmarkManifest, ScenarioFamily


BENCHMARK_DIRECTORY = Path(__file__).resolve().parent
DEFAULT_MANIFEST_PATH = BENCHMARK_DIRECTORY / "manifest.json"
DEFAULT_SCENARIOS_PATH = BENCHMARK_DIRECTORY / "scenarios.jsonl"


class BenchmarkLoadError(ValueError):
    """Raised when benchmark files cannot be loaded or validated."""


@dataclass(frozen=True)
class BenchmarkDataset:
    manifest: BenchmarkManifest
    scenarios: tuple[ScenarioFamily, ...]


def _validate_scenario_observables(
    scenario: ScenarioFamily,
    path: Path,
    line_number: int,
) -> None:
    """Ensure every evaluation check uses a supported evidence observable."""

    for variant in scenario.variants:
        for check in variant.evaluation_checks:
            if check.observable not in OBSERVABLE_PATHS:
                raise BenchmarkLoadError(
                    f"Unsupported observable '{check.observable}' "
                    f"in scenario '{scenario.scenario_family_id}', "
                    f"variant '{variant.variant_id}', "
                    f"check '{check.check_id}', "
                    f"file {path}, line {line_number}."
                )
            
def _read_json_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError as exc:
        raise BenchmarkLoadError(
            f"Could not read benchmark file {path}: {exc}"
        ) from exc

def load_manifest(
    path: Path = DEFAULT_MANIFEST_PATH,
) -> BenchmarkManifest:
    """Load and validate benchmark manifest JSON."""

    raw_json = _read_json_text(path)

    try:
        return BenchmarkManifest.model_validate_json(raw_json)
    except ValidationError as exc:
        raise BenchmarkLoadError(
            f"Manifest validation failed for {path}:\n{exc}"
        ) from exc

def load_scenarios(
    path: Path = DEFAULT_SCENARIOS_PATH,
) -> tuple[ScenarioFamily, ...]:
    """Load and validate scenario families from a JSONL file."""

    scenarios: list[ScenarioFamily] = []
    seen_ids: set[str] = set()

    try:
        with path.open("r", encoding="utf-8") as file:
            for line_number, line in enumerate(file, start=1):
                if not line.strip():
                    raise BenchmarkLoadError(
                        f"Blank line in {path} at line {line_number}."
                    )

                try:
                    data = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise BenchmarkLoadError(
                        f"Invalid JSON in {path}, line {line_number}, "
                        f"column {exc.colno}: {exc.msg}"
                    ) from exc

                try:
                    scenario = ScenarioFamily.model_validate_json(line)
                except ValidationError as exc:
                    raise BenchmarkLoadError(
                        f"Scenario validation failed in {path}, "
                        f"line {line_number}:\n{exc}"
                    ) from exc

                _validate_scenario_observables(
                    scenario=scenario,
                    path=path,
                    line_number=line_number,
                )

                scenario_id = scenario.scenario_family_id

                if scenario_id in seen_ids:
                    raise BenchmarkLoadError(
                        f"Duplicate scenario_family_id '{scenario_id}' "
                        f"in {path}, line {line_number}."
                    )

                seen_ids.add(scenario_id)
                scenarios.append(scenario)

    except OSError as exc:
        raise BenchmarkLoadError(
            f"Could not read scenarios file {path}: {exc}"
        ) from exc

    if not scenarios:
        raise BenchmarkLoadError(
            f"No scenarios found in {path}."
        )

    return tuple(scenarios)


def load_benchmark(
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
    scenarios_path: Path = DEFAULT_SCENARIOS_PATH,
) -> BenchmarkDataset:
    """Load and validate the complete benchmark dataset."""

    manifest = load_manifest(manifest_path)
    scenarios = load_scenarios(scenarios_path)

    return BenchmarkDataset(
        manifest=manifest,
        scenarios=scenarios,
    )



def condition_coverage(dataset: BenchmarkDataset) -> dict[str, Any]:
    """Return observed and missing execution-condition types in the dataset."""
    from research.benchmarks.schemas import ExecutionConditionType

    observed = {
        condition.condition_type.value
        for scenario in dataset.scenarios
        for variant in scenario.variants
        for condition in variant.execution_conditions
    }
    required = {item.value for item in ExecutionConditionType}
    return {
        "observed": sorted(observed),
        "missing": sorted(required - observed),
        "complete": required <= observed,
        "scenario_family_count": len(dataset.scenarios),
        "variant_count": sum(len(item.variants) for item in dataset.scenarios),
    }
