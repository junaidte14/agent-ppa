from __future__ import annotations

import csv
import json
from dataclasses import asdict
from pathlib import Path
from typing import Any

from research.experiments.runner import ExperimentMatrixResult
from research.metrics.summary import build_experiment_summary


def result_as_dict(result: ExperimentMatrixResult) -> dict[str, Any]:
    return asdict(result)


def write_json_report(result: ExperimentMatrixResult, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(result_as_dict(result), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return path


def write_summary_report(result: ExperimentMatrixResult, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(build_experiment_summary(result), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return path


def write_csv_report(result: ExperimentMatrixResult, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "trial_id", "profile_name", "experiment_id", "scenario_family_id",
        "variant_id", "trial_number", "execution_status", "evaluation_status",
        "total_checks", "passed_checks", "failed_checks",
        "inconclusive_checks", "duration_ms",
    ]
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=fieldnames)
        writer.writeheader()
        for profile in result.profile_results:
            for trial in profile.trial_records:
                writer.writerow({
                    "trial_id": trial.trial_id,
                    "profile_name": profile.profile_name,
                    "experiment_id": profile.experiment_id or "",
                    **{
                        key: getattr(trial, key)
                        for key in fieldnames[3:]
                    },
                })
    return path


def write_check_report(result: ExperimentMatrixResult, path: Path) -> Path:
    """Write one row per check so failures can be filtered and audited."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = [
        "trial_id", "profile_name", "scenario_family_id", "variant_id",
        "trial_number", "check_id", "purpose", "severity", "status",
        "observable", "operator", "expected_value", "actual_value",
        "failure_reason",
    ]
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=fields)
        writer.writeheader()
        for profile in result.profile_results:
            for trial in profile.trial_records:
                for check in trial.evaluation_report.get("check_results", []):
                    writer.writerow({
                        "trial_id": trial.trial_id,
                        "profile_name": profile.profile_name,
                        "scenario_family_id": trial.scenario_family_id,
                        "variant_id": trial.variant_id,
                        "trial_number": trial.trial_number,
                        **check,
                        "expected_value": json.dumps(check.get("expected_value"), ensure_ascii=False),
                        "actual_value": json.dumps(check.get("actual_value"), ensure_ascii=False),
                    })
    return path


def write_evidence_jsonl(result: ExperimentMatrixResult, path: Path) -> Path:
    """Export the complete structured evidence snapshot for every trial."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as file:
        for profile in result.profile_results:
            for trial in profile.trial_records:
                record = {
                    "trial_id": trial.trial_id,
                    "profile_name": profile.profile_name,
                    "profile_config": profile.profile_config,
                    "scenario_family_id": trial.scenario_family_id,
                    "variant_id": trial.variant_id,
                    "trial_number": trial.trial_number,
                    "evidence": trial.evidence,
                }
                file.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")
    return path
