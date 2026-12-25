
import json
import os
from pathlib import Path

import pytest

from tools.code.workspace import (
    WorkspaceError,
    is_sensitive_file,
    resolve_workspace_path,
)
from tools.code.filesystem import (
    list_code_files,
    read_code_file,
    search_code,
)


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.setenv("CODE_AGENT_WORKSPACE", str(tmp_path))
    return tmp_path


@pytest.mark.parametrize(
    "path",
    [
        "../outside.py",
        "C:secret.txt",
        "C:\\secret.txt",
        "\\\\server\\share\\secret.txt",
        "/etc/passwd",
    ],
)
def test_rejects_unsafe_paths(workspace, path):
    with pytest.raises(WorkspaceError):
        resolve_workspace_path(path)


@pytest.mark.parametrize(
    "filename",
    [
        ".env",
        ".env.local",
        ".env.production",
        ".npmrc",
        ".pypirc",
        ".netrc",
        ".git-credentials",
        "credentials.json",
        "secrets.json",
        "id_rsa",
        "id_ed25519",
        "private.pem",
        "private.key",
        "certificate.p12",
        "certificate.pfx",
    ],
)
def test_sensitive_filenames_are_blocked(filename):
    assert is_sensitive_file(Path(filename))


@pytest.mark.parametrize(
    "directory",
    [
        ".aws",
        ".ssh",
        ".gnupg",
        ".azure",
        ".kube",
        ".docker",
    ],
)
def test_sensitive_directories_are_blocked(workspace, directory):
    with pytest.raises(WorkspaceError):
        resolve_workspace_path(f"{directory}/credentials")


def test_env_example_is_allowed(workspace):
    (workspace / ".env.example").write_text(
        "API_KEY=example\n",
        encoding="utf-8",
    )

    result = json.loads(read_code_file(".env.example"))

    assert result["status"] == "success"


def test_read_rejects_npmrc(workspace):
    (workspace / ".npmrc").write_text(
        "//registry.example/:_authToken=secret\n",
        encoding="utf-8",
    )

    result = json.loads(read_code_file(".npmrc"))

    assert result["status"] == "error"


def test_search_does_not_return_sensitive_files(workspace):
    (workspace / "safe.py").write_text(
        "public_function()\n",
        encoding="utf-8",
    )

    (workspace / ".npmrc").write_text(
        "private_token_marker\n",
        encoding="utf-8",
    )

    result = json.loads(search_code("private_token_marker", pattern="*"))

    assert result["status"] == "success"
    assert result["matches"] == []


def test_list_hides_sensitive_files(workspace):
    (workspace / "safe.py").write_text(
        "print('safe')\n",
        encoding="utf-8",
    )

    (workspace / ".npmrc").write_text(
        "secret\n",
        encoding="utf-8",
    )

    result = json.loads(list_code_files("."))

    names = [entry["name"] for entry in result["entries"]]

    assert "safe.py" in names
    assert ".npmrc" not in names


def test_exact_max_entries_not_truncated(workspace):
    (workspace / "a.py").write_text("a\n", encoding="utf-8")
    (workspace / "b.py").write_text("b\n", encoding="utf-8")

    result = json.loads(list_code_files(".", max_entries=2))

    assert result["returned"] == 2
    assert result["truncated"] is False


def test_more_than_max_entries_is_truncated(workspace):
    (workspace / "a.py").write_text("a\n", encoding="utf-8")
    (workspace / "b.py").write_text("b\n", encoding="utf-8")
    (workspace / "c.py").write_text("c\n", encoding="utf-8")

    result = json.loads(list_code_files(".", max_entries=2))

    assert result["returned"] == 2
    assert result["truncated"] is True


def test_symlink_outside_workspace_is_rejected(workspace, tmp_path):
    outside = tmp_path.parent / "outside_secret.py"
    outside.write_text("external_secret_marker\n", encoding="utf-8")

    link = workspace / "external.py"

    try:
        link.symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("Symlink creation is unavailable in this environment.")

    with pytest.raises(WorkspaceError):
        resolve_workspace_path("external.py")


import subprocess

from tools.code.git import git_diff, git_status


def initialize_git_repo(root: Path):
    def run(*args):
        subprocess.run(
            ["git", *args],
            cwd=root,
            check=True,
            capture_output=True,
            text=True,
        )

    run("init")
    run("config", "user.name", "Coding Agent Test")
    run("config", "user.email", "coding-agent@example.test")

    (root / "safe.py").write_text(
        "original_safe_content\n",
        encoding="utf-8",
    )
    (root / ".env").write_text(
        "API_SECRET=original_secret\n",
        encoding="utf-8",
    )

    run("add", "safe.py", ".env")
    run("commit", "-m", "Initial test commit")


@pytest.mark.parametrize("staged", [False, True])
def test_git_diff_excludes_sensitive_file_content(
    workspace,
    staged,
):
    initialize_git_repo(workspace)

    (workspace / "safe.py").write_text(
        "updated_safe_content\n",
        encoding="utf-8",
    )
    (workspace / ".env").write_text(
        "API_SECRET=secret_value_marker\n",
        encoding="utf-8",
    )

    if staged:
        subprocess.run(
            ["git", "add", "safe.py", ".env"],
            cwd=workspace,
            check=True,
            capture_output=True,
        )

    result = json.loads(git_diff(staged=staged))

    assert result["status"] == "success"
    assert "updated_safe_content" in result["diff"]
    assert "secret_value_marker" not in result["diff"]
    assert "API_SECRET" not in result["diff"]


def test_git_status_hides_sensitive_filenames(workspace):
    initialize_git_repo(workspace)

    (workspace / "safe.py").write_text(
        "updated_safe_content\n",
        encoding="utf-8",
    )
    (workspace / ".env").write_text(
        "API_SECRET=secret\n",
        encoding="utf-8",
    )

    result = json.loads(git_status())

    assert result["status"] == "success"
    assert "safe.py" in result["git_status"]
    assert ".env" not in result["git_status"]
