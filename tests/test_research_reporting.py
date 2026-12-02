import csv
import json

import pytest

from research.benchmarks.loader import load_benchmark
from research.experiments.reporting import (
    write_check_report,
    write_csv_report,
    write_evidence_jsonl,
    write_json_report,
    write_summary_report,
)
from research.experiments.runner import ExperimentRunner
from research.metrics.summary import build_experiment_summary, wilson_interval


def _result():
    return ExperimentRunner().run(
        dataset=load_benchmark(),
        profile_names=["baseline", "full"],
        repetitions=2,
        persist=False,
    )


def test_wilson_interval_handles_valid_and_empty_counts():
    interval = wilson_interval(5, 10)
    assert 0 <= interval["lower"] < 0.5 < interval["upper"] <= 1
    assert wilson_interval(0, 0) == {"lower": None, "upper": None}


def test_wilson_interval_rejects_invalid_counts():
    with pytest.raises(ValueError):
        wilson_interval(3, 2)


def test_experiment_summary_includes_dataset_hash_profiles_and_pass_k():
    result = _result()
    summary = build_experiment_summary(result)

    assert len(summary["benchmark"]["sha256"]) == 64
    assert summary["profile_count"] == 2
    assert summary["profiles"][0]["pass_k_rate"] == 2 / 11
    assert summary["profiles"][1]["pass_k_rate"] == 1.0
    assert "deterministic synthetic" in summary["interpretation_note"]


def test_reporting_exports_trials_checks_evidence_and_summary(tmp_path):
    result = _result()
    json_path = write_json_report(result, tmp_path / "run.json")
    csv_path = write_csv_report(result, tmp_path / "trials.csv")
    checks_path = write_check_report(result, tmp_path / "checks.csv")
    evidence_path = write_evidence_jsonl(result, tmp_path / "evidence.jsonl")
    summary_path = write_summary_report(result, tmp_path / "summary.json")

    payload = json.loads(json_path.read_text(encoding="utf-8"))
    assert payload["dataset_sha256"] == result.dataset_sha256
    assert payload["profile_results"][1]["trial_records"][0]["evidence"]

    with csv_path.open(encoding="utf-8", newline="") as file:
        trial_rows = list(csv.DictReader(file))
    with checks_path.open(encoding="utf-8", newline="") as file:
        check_rows = list(csv.DictReader(file))

    evidence_rows = [json.loads(line) for line in evidence_path.read_text(encoding="utf-8").splitlines()]
    summary = json.loads(summary_path.read_text(encoding="utf-8"))

    assert len(trial_rows) == 44
    assert len(check_rows) == 164
    assert len(evidence_rows) == 44
    assert summary["profile_count"] == 2
    assert all(row["trial_id"] for row in trial_rows)
    assert all("tool_calls" in row["evidence"] for row in evidence_rows)
