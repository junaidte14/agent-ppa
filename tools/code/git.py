import json
import os
from pathlib import Path
import subprocess
from typing import Any

from tools.base import Tool
from tools.code.schemas import (
    GitStatusInput,
    GitDiffInput,
)
from tools.code.workspace import (
    WorkspaceError,
    get_workspace_root,
    is_blocked_path,
)

GIT_TIMEOUT_SECONDS = 15

def _json_result(data: dict[str, Any]) -> str:
    return json.dumps(data, ensure_ascii=False)


def _run_git(arguments: list[str]) -> subprocess.CompletedProcess:
    root = get_workspace_root()

    environment = os.environ.copy()
    environment["GIT_TERMINAL_PROMPT"] = "0"
    environment["GIT_PAGER"] = "cat"
    environment["GIT_OPTIONAL_LOCKS"] = "0"

    return subprocess.run(
        ["git", *arguments],
        cwd=root,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=GIT_TIMEOUT_SECONDS,
        check=False,
    )


def _filter_git_status(output: str) -> str:
    """
    Filter sensitive paths from Git's NUL-delimited porcelain output.
    """
    records = output.split("\0")
    safe_records = []

    for record in records:
        if not record:
            continue

        # Preserve the branch header.
        if record.startswith("## "):
            safe_records.append(record)
            continue

        # Porcelain v1 records contain two status characters,
        # one space, and then the filename.
        if len(record) < 4:
            continue

        relative_path = record[3:]

        if is_blocked_path(Path(relative_path)):
            continue

        safe_records.append(record)

    return "\n".join(safe_records)


def git_status() -> str:
    try:
        result = _run_git([
            "status",
            "--porcelain=v1",
            "-z",
            "--branch",
            "--no-renames",
            "--untracked-files=normal",
        ])

        if result.returncode != 0:
            return _json_result({
                "status": "error",
                "message": "Unable to inspect Git status.",
                "details": result.stderr[:2000],
            })

        filtered_status = _filter_git_status(result.stdout)

        return _json_result({
            "status": "success",
            "workspace": str(get_workspace_root()),
            "git_status": filtered_status[:20000],
            "truncated": len(filtered_status) > 20000,
        })

    except WorkspaceError as exc:
        return _json_result({
            "status": "error",
            "message": str(exc),
        })
    except subprocess.TimeoutExpired:
        return _json_result({
            "status": "error",
            "message": "Git status timed out.",
        })
    except FileNotFoundError:
        return _json_result({
            "status": "error",
            "message": "Git executable was not found.",
        })


def git_diff(
    staged: bool = False,
    max_chars: int = 20000,
) -> str:
    try:
        base_arguments = ["diff", "--no-ext-diff", "--no-textconv",
                          "--no-color", "--no-renames"]

        if staged:
            base_arguments.append("--cached")

        # First obtain changed filenames only.
        names_result = _run_git([
            *base_arguments,
            "--name-only",
            "-z",
        ])

        if names_result.returncode != 0:
            return _json_result({
                "status": "error",
                "message": "Unable to inspect Git changes.",
                "details": names_result.stderr[:2000],
            })

        changed_paths = [
            item for item in names_result.stdout.split("\0")
            if item
        ]

        safe_paths = [
            path for path in changed_paths
            if not is_blocked_path(Path(path))
        ]

        if not safe_paths:
            return _json_result({
                "status": "success",
                "staged": staged,
                "diff": "",
                "total_characters": 0,
                "truncated": False,
            })

        # Use literal pathspecs so filenames cannot be interpreted
        # as Git pathspec patterns.
        pathspecs = [
            f":(literal){path}"
            for path in safe_paths
        ]

        result = _run_git([
            *base_arguments,
            "--unified=3",
            "--",
            *pathspecs,
        ])

        if result.returncode != 0:
            return _json_result({
                "status": "error",
                "message": "Unable to inspect Git diff.",
                "details": result.stderr[:2000],
            })

        diff = result.stdout

        return _json_result({
            "status": "success",
            "staged": staged,
            "diff": diff[:max_chars],
            "total_characters": len(diff),
            "truncated": len(diff) > max_chars,
        })

    except WorkspaceError as exc:
        return _json_result({
            "status": "error",
            "message": str(exc),
        })
    except subprocess.TimeoutExpired:
        return _json_result({
            "status": "error",
            "message": "Git diff timed out.",
        })
    except FileNotFoundError:
        return _json_result({
            "status": "error",
            "message": "Git executable was not found.",
        })


GIT_TOOLS = [
    Tool(
        name="git_status",
        description=(
            "Inspect the current Git branch and working-tree changes "
            "in the configured coding workspace. "
            "Shows modified, staged, deleted, and untracked files. "
            "This operation does not modify the repository."
        ),
        args_schema=GitStatusInput,
        function=git_status,
        required_permission="git:read",
    ),
    Tool(
        name="git_diff",
        description=(
            "Inspect Git changes in the configured coding workspace. "
            "By default, returns unstaged changes. Set staged=true "
            "to inspect staged changes. This operation does not modify "
            "the repository."
        ),
        args_schema=GitDiffInput,
        function=git_diff,
        required_permission="git:read",
    ),
]
