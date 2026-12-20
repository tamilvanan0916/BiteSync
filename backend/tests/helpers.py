"""Helpers for detecting unexpected backend filesystem artefacts."""

import os
from pathlib import Path

EXCLUDED_DIRS = {
    ".git",
    ".pytest_cache",
    ".venv",
    "venv",
    "__pycache__",
}


def snapshot_tree(root: Path) -> dict[str, tuple[str, int, int]]:
    """Return a deterministic snapshot of files and directories."""
    root = Path(root)

    if not root.exists() or not root.is_dir():
        raise FileNotFoundError(f"Snapshot root is unavailable: {root}")

    snapshot = {}

    def handle_walk_error(error: OSError) -> None:
        raise error

    for current, directories, files in os.walk(
        root,
        topdown=True,
        onerror=handle_walk_error,
        followlinks=False,
    ):
        directories[:] = sorted(
            name for name in directories
            if name not in EXCLUDED_DIRS
        )

        current_path = Path(current)

        for name in directories:
            path = current_path / name
            relative = path.relative_to(root).as_posix()
            stat = path.stat()
            snapshot[relative] = ("directory", 0, 0)

        for name in sorted(files):
            path = current_path / name
            relative = path.relative_to(root).as_posix()
            stat = path.stat()
            snapshot[relative] = ("file", stat.st_size, stat.st_mtime_ns)

    return snapshot


def find_snapshot_changes(
    before: dict[str, tuple[str, int, int]],
    after: dict[str, tuple[str, int, int]],
) -> list[str]:
    """Return paths that are new or changed since the baseline."""
    changed = []

    for path, current_state in after.items():
        if path not in before or before[path] != current_state:
            changed.append(path)

    return sorted(changed)
