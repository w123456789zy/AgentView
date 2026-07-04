"""Path safety utilities to prevent directory traversal attacks."""
from pathlib import Path


def safe_resolve(workspace: Path, user_path: str) -> Path:
    """
    Resolve a user-supplied path relative to the workspace, ensuring it
    does not escape the workspace directory.
    """
    # Normalize the path
    workspace = workspace.resolve()

    # Handle absolute paths by making them relative
    if user_path.startswith("/"):
        user_path = user_path.lstrip("/")

    # Resolve the full path
    full_path = (workspace / user_path).resolve()

    # Check that it's within the workspace
    if not str(full_path).startswith(str(workspace)):
        raise ValueError(f"Path traversal detected: {user_path}")

    return full_path


def is_within_workspace(workspace: Path, target: Path) -> bool:
    """Check if a path is within the workspace."""
    try:
        target.resolve().relative_to(workspace.resolve())
        return True
    except ValueError:
        return False