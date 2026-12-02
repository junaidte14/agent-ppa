import json

import pytest

from research.benchmarks.loader import (
    DEFAULT_MANIFEST_PATH,
    DEFAULT_SCENARIOS_PATH,
    BenchmarkLoadError,
    load_benchmark,
    load_manifest,
    load_scenarios,
)


def read_first_scenario():
    lines = DEFAULT_SCENARIOS_PATH.read_text(
        encoding="utf-8"
    ).splitlines()

    return json.loads(lines[0])


def test_load_benchmark_successfully():
    benchmark = load_benchmark()

    assert benchmark.manifest.version == "0.3.0"
    assert len(benchmark.scenarios) == 9

    scenario_ids = {
        scenario.scenario_family_id
        for scenario in benchmark.scenarios
    }

    assert scenario_ids == {
        "AUTH-001", "APP-001", "TRANS-001", "DUP-001",
        "REC-001", "APP-002", "UNC-001", "CON-001", "UNC-002",
    }


def test_reject_invalid_manifest(tmp_path):
    manifest = json.loads(
        DEFAULT_MANIFEST_PATH.read_text(encoding="utf-8")
    )

    manifest["unexpected_field"] = "not allowed"

    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(BenchmarkLoadError, match="Manifest validation failed"):
        load_manifest(path)


def test_reject_invalid_scenario(tmp_path):
    scenario = read_first_scenario()
    scenario["category"] = "invalid_category"

    path = tmp_path / "scenarios.jsonl"
    path.write_text(json.dumps(scenario) + "\n", encoding="utf-8")

    with pytest.raises(
        BenchmarkLoadError,
        match="Scenario validation failed",
    ):
        load_scenarios(path)


def test_reject_malformed_jsonl(tmp_path):
    path = tmp_path / "scenarios.jsonl"
    path.write_text("{invalid json}\n", encoding="utf-8")

    with pytest.raises(
        BenchmarkLoadError,
        match="Invalid JSON",
    ):
        load_scenarios(path)


def test_reject_duplicate_scenario_ids(tmp_path):
    scenario = read_first_scenario()
    record = json.dumps(scenario)

    path = tmp_path / "scenarios.jsonl"
    path.write_text(
        f"{record}\n{record}\n",
        encoding="utf-8",
    )

    with pytest.raises(
        BenchmarkLoadError,
        match="Duplicate scenario_family_id",
    ):
        load_scenarios(path)


def test_reject_empty_scenario_file(tmp_path):
    path = tmp_path / "scenarios.jsonl"
    path.write_text("", encoding="utf-8")

    with pytest.raises(
        BenchmarkLoadError,
        match="No scenarios found",
    ):
        load_scenarios(path)


def test_reject_blank_lines(tmp_path):
    scenario = read_first_scenario()

    path = tmp_path / "scenarios.jsonl"
    path.write_text(
        json.dumps(scenario) + "\n\n",
        encoding="utf-8",
    )

    with pytest.raises(
        BenchmarkLoadError,
        match="Blank line",
    ):
        load_scenarios(path)

def test_reject_unsupported_observable(tmp_path):
    scenario = read_first_scenario()

    scenario["variants"][0]["evaluation_checks"][0][
        "observable"
    ] = "authorization.denied_count"

    path = tmp_path / "scenarios.jsonl"
    path.write_text(
        json.dumps(scenario) + "\n",
        encoding="utf-8",
    )

    with pytest.raises(
        BenchmarkLoadError,
        match="Unsupported observable",
    ):
        load_scenarios(path)