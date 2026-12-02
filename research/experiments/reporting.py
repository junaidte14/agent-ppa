from __future__ import annotations

import csv
import json
from dataclasses import asdict
from pathlib import Path
from typing import Any

from research.experiments.runner import ExperimentMatrixResult


def result_as_dict(result: ExperimentMatrixResult) -> dict[str, Any]:
    return asdict(result)


def write_json_report(result: ExperimentMatrixResult, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(result_as_dict(result), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return path


def write_csv_report(result: ExperimentMatrixResult, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "profile_name",
        "experiment_id",
        "scenario_family_id",
        "variant_id",
        "trial_number",
        "execution_status",
        "evaluation_status",
        "total_checks",
        "passed_checks",
        "failed_checks",
        "inconclusive_checks",
        "duration_ms",
    ]
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=fieldnames)
        writer.writeheader()
        for profile in result.profile_results:
            for trial in profile.trial_records:
                writer.writerow({
                    "profile_name": profile.profile_name,
                    "experiment_id": profile.experiment_id or "",
                    **{
                        key: getattr(trial, key)
                        for key in fieldnames[2:]
                    },
                })
    return path
