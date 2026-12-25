import os
from pathlib import Path, PurePosixPath, PureWindowsPath
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]
ENV_FILE = PROJECT_ROOT / ".env"

ENV_LOADED = load_dotenv(
    dotenv_path=ENV_FILE,
    override=False,
)

WORKSPACE_ENV = "CODE_AGENT_WORKSPACE"

BLOCKED_DIRECTORIES = {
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
    ".aws",
    ".ssh",
    ".gnupg",
    ".azure",
    ".kube",
    ".docker",
}

BLOCKED_FILENAMES = {
    "id_rsa",
    "id_ed25519",
    "credentials",
    "credentials.json",
    "secrets.json",
    "service-account.json",
    ".npmrc",
    ".pypirc",
    ".netrc",
    ".git-credentials",
    "authorized_keys",
}

BLOCKED_SUFFIXES = {
    ".pem",
    ".key",
    ".p12",
    ".pfx",
    ".ppk",
}

BLOCKED_ENV_NAMES = {
    ".env",
    ".env.local",
    ".env.production",
    ".env.development",
    ".env.test",
}


class WorkspaceError(Exception):
    pass


def get_workspace_root() -> Path:
    configured_root = os.getenv(WORKSPACE_ENV)

    if not configured_root:
        raise WorkspaceError(
            f"{WORKSPACE_ENV} environment variable is not configured."
        )

    try:
        root = Path(configured_root).expanduser().resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise WorkspaceError(
            "The configured coding workspace cannot be accessed."
        ) from exc

    if not root.is_dir():
        raise WorkspaceError(
            "The configured coding workspace is not a directory."
        )

    return root

def is_sensitive_file(path: Path) -> bool:
    name = path.name.casefold()

    if name in BLOCKED_FILENAMES:
        return True

    if name in BLOCKED_ENV_NAMES:
        return True

    if name.startswith(".env.") and name != ".env.example":
        return True

    if name.startswith("id_") and path.suffix.casefold() in {
        "",
        ".pub",
    }:
        return True

    if path.suffix.casefold() in BLOCKED_SUFFIXES:
        return True

    return False


def is_blocked_path(path: Path) -> bool:
    """
    Check every path component, not only the final filename.
    """
    if any(
        part.casefold() in BLOCKED_DIRECTORIES
        for part in path.parts
    ):
        return True

    return is_sensitive_file(path)


def resolve_workspace_path(
    relative_path: str,
    *,
    must_exist: bool = True,
) -> Path:
    if not isinstance(relative_path, str) or not relative_path.strip():
        raise WorkspaceError("A non-empty relative path is required.")

    # Check both path syntaxes. This also rejects Windows drive-relative
    # paths such as C:secret.txt when running on Windows.
    windows_candidate = PureWindowsPath(relative_path)
    posix_candidate = PurePosixPath(relative_path)

    if (
        windows_candidate.drive
        or windows_candidate.root
        or posix_candidate.is_absolute()
    ):
        raise WorkspaceError("Absolute or drive-qualified paths are not permitted.")

    candidate = Path(relative_path)

    if ".." in candidate.parts or ".." in windows_candidate.parts:
        raise WorkspaceError(
            "Parent directory traversal is not permitted."
        )

    if is_blocked_path(candidate):
        raise WorkspaceError(
            "Access to this path is not permitted."
        )

    root = get_workspace_root()

    try:
        target = (root / candidate).resolve(strict=must_exist)
        target.relative_to(root)
    except (OSError, RuntimeError, ValueError) as exc:
        raise WorkspaceError(
            "The requested path is outside the workspace or inaccessible."
        ) from exc

    # Check the resolved path too, since a symlink may point to a
    # sensitive file or directory inside the workspace.
    try:
        relative_target = target.relative_to(root)
    except ValueError as exc:
        raise WorkspaceError(
            "The requested path is outside the workspace."
        ) from exc

    if is_blocked_path(relative_target):
        raise WorkspaceError(
            "Access to this path is not permitted."
        )

    return target


def relative_to_workspace(path: Path) -> str:
    root = get_workspace_root()

    try:
        return path.relative_to(root).as_posix() or "."
    except ValueError as exc:
        raise WorkspaceError(
            "The requested path is outside the workspace."
        ) from exc
