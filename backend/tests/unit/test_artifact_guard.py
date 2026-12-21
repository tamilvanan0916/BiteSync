"""Tests for recursive backend artefact detection."""

import os

import pytest

from tests.helpers import find_snapshot_changes, snapshot_tree


def test_snapshot_detects_new_file(tmp_path):
    baseline = snapshot_tree(tmp_path)

    (tmp_path / "unexpected.db").write_bytes(b"new artefact")

    current = snapshot_tree(tmp_path)

    assert find_snapshot_changes(baseline, current) == ["unexpected.db"]


def test_snapshot_accepts_existing_baseline_files(tmp_path):
    existing = tmp_path / "existing.db"
    existing.write_bytes(b"existing data")

    baseline = snapshot_tree(tmp_path)
    current = snapshot_tree(tmp_path)

    assert find_snapshot_changes(baseline, current) == []


def test_snapshot_ignores_transient_directories(tmp_path):
    for name in (".git", ".pytest_cache", ".venv", "__pycache__"):
        directory = tmp_path / name
        directory.mkdir()
        (directory / "ignored.db").write_bytes(b"ignored")

    baseline = snapshot_tree(tmp_path)

    assert baseline == {}


def test_snapshot_fails_when_root_is_missing(tmp_path):
    missing_root = tmp_path / "missing"

    with pytest.raises(FileNotFoundError):
        snapshot_tree(missing_root)


def test_snapshot_fails_closed_on_walk_error(tmp_path, monkeypatch):
    def failing_walk(*args, **kwargs):
        if kwargs.get("onerror") is not None:
            kwargs["onerror"](PermissionError("simulated scan failure"))
        yield

    monkeypatch.setattr(os, "walk", failing_walk)

    with pytest.raises(PermissionError):
        snapshot_tree(tmp_path)
