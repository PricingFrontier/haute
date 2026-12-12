"""Contained artifact paths and the cross-process project mutation lock."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path

import pytest

from haute import _file_ops
from haute._artifact_paths import ProjectWriteRefusedError, safe_path, write_project_files
from haute._pipeline_repair import PipelineRepairError
from haute._project_mutation_lock import ProjectMutationLock
from tests._project import use_project


def _files(root: Path) -> dict[str, bytes]:
    """Every file under *root*, by its path from it: what a write left, staging files too."""
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def test_project_files_are_written_and_removed_together(tmp_path: Path) -> None:
    project = tmp_path / "project"
    project.mkdir()
    (project / "kept.txt").write_bytes(b"old")
    (project / "stale.yml").write_bytes(b"stale")

    write_project_files(
        project, {"kept.txt": b"new", "ci/made.yml": b"made"}, removes=["stale.yml"]
    )

    assert _files(project) == {"kept.txt": b"new", "ci/made.yml": b"made"}


def test_a_project_write_that_fails_part_way_puts_every_file_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Codex review R2-2: two files the editor writes together, the second refused (a file
    another program holds open on Windows), leave neither changed, so the pair a lock's key
    names is never half new."""
    project = tmp_path / "project"
    project.mkdir()
    (project / "uv.lock").write_bytes(b"old lock")
    (project / "requirements.lock.txt").write_bytes(b"old export")
    (project / "stale.yml").write_bytes(b"stale")
    replace = _file_ops._replace_with_windows_contention_retry

    def refuses_the_export(source: Path, target: Path) -> None:
        # The new export's publication only: putting the old one back is allowed.
        if target.name == "requirements.lock.txt" and source.suffix == ".tmp":
            raise PermissionError(13, "held open by another program", str(target))
        replace(source, target)

    monkeypatch.setattr(_file_ops, "_replace_with_windows_contention_retry", refuses_the_export)

    with pytest.raises(PermissionError):
        write_project_files(
            project,
            {"uv.lock": b"new lock", "requirements.lock.txt": b"new export"},
            removes=["stale.yml"],
        )

    assert _files(project) == {
        "uv.lock": b"old lock",
        "requirements.lock.txt": b"old export",
        "stale.yml": b"stale",
    }


def test_a_project_write_through_a_link_or_onto_a_folder_is_refused_before_anything_changes(
    tmp_path: Path,
) -> None:
    """Codex review R2-1: the editor's writes of project files go through the project's
    path rules, so a file that is a link to one outside the project is never written
    through, and neither is anything else of the same write."""
    project = tmp_path / "project"
    project.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_bytes(b"someone else's")
    (project / "first.txt").write_bytes(b"old")
    os.link(outside, project / "linked.txt")
    (project / "folder.txt").mkdir()

    for rel, problem in (("linked.txt", "hard link"), ("folder.txt", "folder, not a file")):
        with pytest.raises(ProjectWriteRefusedError, match=f"{rel} .*{problem}"):
            write_project_files(project, {"first.txt": b"new", rel: b"new"})
        with pytest.raises(ProjectWriteRefusedError, match=rel):
            write_project_files(project, {"first.txt": b"new"}, removes=[rel])

    assert outside.read_bytes() == b"someone else's"
    assert (project / "first.txt").read_bytes() == b"old"
    assert (project / "folder.txt").is_dir()


def test_safe_path_rejects_lexical_and_alias_paths(tmp_path: Path) -> None:
    for value in ("../x", ".git/x", ".haute/x", str((tmp_path / "x").resolve())):
        with pytest.raises(PipelineRepairError):
            safe_path(tmp_path, value)
    target = tmp_path / "target.py"
    target.write_text("x")
    hard_link = tmp_path / "hard-linked.py"
    os.link(target, hard_link)
    with pytest.raises(PipelineRepairError):
        safe_path(tmp_path, "hard-linked.py")
    hard_link.unlink()
    link = tmp_path / "linked.py"
    try:
        link.symlink_to(target)
    except OSError:
        pytest.skip("symlink creation is unavailable on this platform")
    with pytest.raises(PipelineRepairError):
        safe_path(tmp_path, "linked.py")


@pytest.mark.asyncio
async def test_project_mutation_locks_serialize_and_cancel_cleanly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_project(tmp_path)
    first, second = ProjectMutationLock(), ProjectMutationLock()
    await first.acquire()
    waiting = asyncio.create_task(second.acquire())
    await asyncio.sleep(0.05)
    assert not waiting.done()
    waiting.cancel()
    with pytest.raises(asyncio.CancelledError):
        await waiting
    assert not second.locked()
    first.release()
    assert await second.acquire()
    second.release()
