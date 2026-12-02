from __future__ import annotations

import argparse
from datetime import datetime, timezone
from pathlib import Path
import sys

from research.benchmarks.loader import (
    condition_coverage,
    load_benchmark,
)
from research.config.profiles import list_ablation_profiles, list_profiles
from research.experiments.reporting import (
    write_check_report,
    write_csv_report,
    write_evidence_jsonl,
    write_json_report,
    write_summary_report,
)
from research.experiments.runner import ExperimentRunner


DEFAULT_OUTPUT_DIRECTORY = Path("research/results")


def _print_profiles() -> None:
    profiles = list_profiles() + list_ablation_profiles()
    print("Research execution profiles and optional ablations")
    print("=" * 78)
    for profile in profiles:
        enabled = [
            key for key in (
                "authorization",
                "human_approval",
                "idempotency",
                "retry",
                "recovery",
                "conflict_detection",
            )
            if profile[key]
        ]
        print(f"{profile['name']:<16} {', '.join(enabled) if enabled else 'no safeguards'}")
        print(f"  {profile['description']}")


def _validate_benchmark() -> int:
    dataset = load_benchmark()
    coverage = condition_coverage(dataset)
    print(f"Benchmark: {dataset.manifest.benchmark_name}")
    print(f"ID: {dataset.manifest.benchmark_id}")
    print(f"Version: {dataset.manifest.version}")
    print(f"Scenario families: {coverage['scenario_family_count']}")
    print(f"Scenario variants: {coverage['variant_count']}")
    print("Execution-condition coverage:")
    for condition in coverage["observed"]:
        print(f"  [x] {condition}")
    for condition in coverage["missing"]:
        print(f"  [ ] {condition}")
    print(f"Coverage complete: {'yes' if coverage['complete'] else 'no'}")
    if not coverage["complete"]:
        return 1
    print("Dataset files passed schema and observable validation.")
    return 0


def _parse_profiles(value: str) -> list[str] | None:
    names = [item.strip().lower() for item in value.split(",") if item.strip()]
    if not names:
        raise argparse.ArgumentTypeError(
            "Specify 'all' or a comma-separated list of profile names."
        )
    return names


def _run(args: argparse.Namespace) -> int:
    dataset = load_benchmark()
    profiles = _parse_profiles(args.profiles)
    runner = ExperimentRunner()
    result = runner.run(
        dataset=dataset,
        profile_names=profiles,
        repetitions=args.repetitions,
        experiment_name=args.name,
        persist=not args.dry_run,
    )

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    output_directory = Path(args.output_dir)
    json_path = write_json_report(
        result,
        output_directory / f"benchmark_run_{timestamp}.json",
    )
    csv_path = write_csv_report(
        result,
        output_directory / f"benchmark_trials_{timestamp}.csv",
    )
    checks_path = write_check_report(
        result,
        output_directory / f"benchmark_checks_{timestamp}.csv",
    )
    evidence_path = write_evidence_jsonl(
        result,
        output_directory / f"benchmark_evidence_{timestamp}.jsonl",
    )
    summary_path = write_summary_report(
        result,
        output_directory / f"benchmark_summary_{timestamp}.json",
    )

    print(f"Benchmark: {result.benchmark_name} v{result.benchmark_version}")
    print(f"Dataset SHA-256: {result.dataset_sha256}")
    print(f"Persistence: {'PostgreSQL' if result.persisted else 'dry-run (not persisted)'}")
    print(f"Repetitions per scenario variant: {result.repetitions}")
    print()
    print(
        f"{'PROFILE':<16} {'TRIALS':>7} {'PASSED':>7} "
        f"{'FAILED':>7} {'INCONCL.':>9} {'CHECKS':>8}"
    )
    print("-" * 60)
    for item in result.profile_results:
        print(
            f"{item.profile_name:<16} {item.total_trials:>7} "
            f"{item.passed_trials:>7} {item.failed_trials:>7} "
            f"{item.inconclusive_trials:>9} {item.total_checks:>8}"
        )
        if item.experiment_id:
            print(f"  experiment_id={item.experiment_id}")
    print()
    print(f"JSON report:     {json_path}")
    print(f"Trial CSV:       {csv_path}")
    print(f"Check CSV:       {checks_path}")
    print(f"Evidence JSONL:  {evidence_path}")
    print(f"Summary JSON:    {summary_path}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m research",
        description="Validate and execute the PPA research benchmark.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser(
        "validate",
        help="Validate benchmark schema and execution-condition coverage.",
    )
    subparsers.add_parser(
        "profiles",
        help="List registered research execution profiles.",
    )

    run_parser = subparsers.add_parser(
        "run",
        help="Execute benchmark variants across selected profiles.",
    )
    run_parser.add_argument(
        "--profiles",
        default="all",
        help="Use 'all', 'ablations', or a comma-separated selection such as 'all,ablations'. Default: all.",
    )
    run_parser.add_argument(
        "--repetitions",
        type=int,
        default=1,
        help="Number of repetitions for every scenario variant (default: 1).",
    )
    run_parser.add_argument(
        "--name",
        default="PPA benchmark experiment",
        help="Experiment name prefix.",
    )
    run_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Execute and report without PostgreSQL persistence.",
    )
    run_parser.add_argument(
        "--output-dir",
        default=str(DEFAULT_OUTPUT_DIRECTORY),
        help="Directory for JSON and CSV reports.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "validate":
            return _validate_benchmark()
        if args.command == "profiles":
            _print_profiles()
            return 0
        if args.command == "run":
            if args.repetitions < 1:
                parser.error("--repetitions must be at least 1.")
            return _run(args)
    except Exception as exc:
        print(f"Research command failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
