"""Session-wide backend artefact guard."""

from pathlib import Path

import pytest

from tests.helpers import find_snapshot_changes, snapshot_tree

BACKEND_ROOT = Path(__file__).resolve().parents[1]


def pytest_sessionstart(session):
    session.config._bitesync_artifact_baseline = snapshot_tree(BACKEND_ROOT)


def pytest_sessionfinish(session, exitstatus):
    baseline = getattr(
        session.config,
        "_bitesync_artifact_baseline",
        None,
    )

    if baseline is None:
        session.exitstatus = pytest.ExitCode.TESTS_FAILED
        return

    try:
        current = snapshot_tree(BACKEND_ROOT)
        changes = find_snapshot_changes(baseline, current)
    except OSError as error:
        print(f"\nBiteSync artefact guard could not scan backend: {error}")
        session.exitstatus = pytest.ExitCode.TESTS_FAILED
        return

    if changes:
        print("\nUnexpected backend filesystem changes detected:")
        for path in changes:
            print(f"  {path}")
        session.exitstatus = pytest.ExitCode.TESTS_FAILED
