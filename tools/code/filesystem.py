import json
import os
from pathlib import Path
from typing import Any

from tools.base import Tool
from tools.code.schemas import (
    ListCodeFilesInput,
    ReadCodeFileInput,
    SearchCodeInput,
)
from tools.code.workspace import (
    WorkspaceError,
    get_workspace_root,
    resolve_workspace_path,
    relative_to_workspace,
    is_sensitive_file,
)

MAX_FILE_BYTES = 1_000_000
MAX_LINE_LENGTH = 2_000

IGNORED_DIRECTORIES = {
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    ".pytest_cache",
    "node_modules",
    ".mypy_cache",
    ".ruff_cache",
    "dist",
    "build",
}

def _json_result(data: dict[str, Any]) -> str:
    return json.dumps(data, ensure_ascii=False, default=str)

def _error(message: str) -> str:
    return _json_result({
        "status": "error",
        "message": message,
    })


def list_code_files(
    path: str = ".",
    max_entries: int = 100,
) -> str:
    try:
        directory = resolve_workspace_path(path)

        if not directory.is_dir():
            return _error("The requested path is not a directory.")

        
        entries = []
        truncated = False

        for entry in sorted(
            directory.iterdir(),
            key=lambda item: item.name.lower(),
        ):
            if entry.name.lower() in {
                name.lower() for name in IGNORED_DIRECTORIES
            }:
                continue

            if is_sensitive_file(entry):
                continue

            if entry.is_symlink():
                continue

            if entry.is_dir():
                entry_type = "directory"
            elif entry.is_file():
                entry_type = "file"
            else:
                continue

            if len(entries) >= max_entries:
                truncated = True
                break

            entries.append({
                "name": entry.name,
                "path": relative_to_workspace(entry),
                "type": entry_type,
            })

        return _json_result({
            "status": "success",
            "directory": relative_to_workspace(directory),
            "entries": entries,
            "returned": len(entries),
            "truncated": truncated,
        })

    except WorkspaceError as exc:
        return _error(str(exc))
    except OSError:
        return _error("Unable to list the requested directory.")


def read_code_file(path: str) -> str:
    try:
        file_path = resolve_workspace_path(path)

        if not file_path.is_file():
            return _error("The requested path is not a file.")

        file_size = file_path.stat().st_size

        if file_size > MAX_FILE_BYTES:
            return _error(
                f"File exceeds the {MAX_FILE_BYTES}-byte read limit."
            )

        content = file_path.read_bytes()

        if b"\x00" in content:
            return _error("Binary files are not supported.")

        try:
            text = content.decode("utf-8")
        except UnicodeDecodeError:
            return _error("The file is not valid UTF-8 text.")

        return _json_result({
            "status": "success",
            "path": relative_to_workspace(file_path),
            "size_bytes": file_size,
            "content": text,
        })

    except WorkspaceError as exc:
        return _error(str(exc))
    except OSError:
        return _error("Unable to read the requested file.")



def _iter_search_files(root: Path, pattern: str):
    """
    Walk the workspace without following directory symlinks.
    Exclude blocked directories and sensitive files before yielding.
    """
    for current_root, directories, filenames in os.walk(
        root,
        topdown=True,
        followlinks=False,
    ):
        current_path = Path(current_root)

        directories[:] = [
            name
            for name in directories
            if name.casefold() not in {
                item.casefold() for item in IGNORED_DIRECTORIES
            }
            and name.casefold() not in {
                item.casefold() for item in {
                    ".aws", ".ssh", ".gnupg", ".azure",
                    ".kube", ".docker",
                }
            }
            and not (current_path / name).is_symlink()
        ]

        for filename in filenames:
            file_path = current_path / filename

            if not file_path.match(pattern):
                continue

            try:
                resolved = file_path.resolve(strict=True)
                relative = resolved.relative_to(root)
            except (OSError, RuntimeError, ValueError):
                continue

            if is_sensitive_file(relative):
                continue

            if resolved.is_file():
                yield resolved


def search_code(
    query: str,
    pattern: str = "*.py",
    max_results: int = 50,
) -> str:
    if not query.strip():
        return _error("Search query cannot be empty.")

    try:
        root = get_workspace_root()
        matches = []
        truncated = False

        for file_path in _iter_search_files(root, pattern):
            try:
                if file_path.stat().st_size > MAX_FILE_BYTES:
                    continue

                content = file_path.read_text(
                    encoding="utf-8",
                    errors="strict",
                )

            except (OSError, UnicodeDecodeError):
                continue

            for line_number, line in enumerate(
                content.splitlines(),
                start=1,
            ):
                if query.casefold() not in line.casefold():
                    continue

                matches.append({
                    "path": relative_to_workspace(file_path),
                    "line": line_number,
                    "content": line[:MAX_LINE_LENGTH],
                })

                if len(matches) >= max_results:
                    truncated = True
                    break

            if truncated:
                break

        return _json_result({
            "status": "success",
            "query": query,
            "pattern": pattern,
            "matches": matches,
            "returned": len(matches),
            "truncated": truncated,
        })

    except WorkspaceError as exc:
        return _error(str(exc))
    except OSError:
        return _error("Unable to search the workspace.")


FILESYSTEM_TOOLS = [
    Tool(
        name="list_code_files",
        description=(
            "List files and directories inside the configured coding workspace. "
            "Use this to understand repository structure. "
            "Paths must be relative to the workspace."
        ),
        args_schema=ListCodeFilesInput,
        function=list_code_files,
        required_permission="code:read",
    ),
    Tool(
        name="read_code_file",
        description=(
            "Read the UTF-8 text contents of a file inside the coding workspace. "
            "Use this to inspect source code, configuration, documentation, "
            "and tests. Binary and oversized files are not supported."
        ),
        args_schema=ReadCodeFileInput,
        function=read_code_file,
        required_permission="code:read",
    ),
    Tool(
        name="search_code",
        description=(
            "Search for literal text inside repository files. "
            "Use the pattern argument to filter filenames, for example '*.py'. "
            "Returns matching file paths, line numbers, and matching lines."
        ),
        args_schema=SearchCodeInput,
        function=search_code,
        required_permission="code:read",
    ),
]
