"""Contained artifact paths and the cross-process project mutation lock."""

from __future__ import annotations

import asyncio
import os
import re
from pathlib import Path

import pytest

from haute._artifact_paths import ProjectWriteRefusedError, project_write_targets, safe_path
from haute._pipeline_repair import PipelineRepairError
from haute._project_mutation_lock import ProjectMutationLock
from tests._project import use_project


def test_every_path_a_save_of_the_projects_own_files_writes_is_held_to_the_path_rules(
    tmp_path: Path,
) -> None:
    """Codex review R2-1: the editor's saves of the project's own files (Push's take-in of
    CI's lock, Have CI make it) hold every path they write or remove to the project's rules,
    before anything is recorded: a link or a hard link to a file outside is never written
    through, a folder is no file, and a path never leads out."""
    project = tmp_path / "project"
    project.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_bytes(b"someone else's")
    (project / "first.txt").write_bytes(b"old")
    os.link(outside, project / "linked.txt")
    (project / "folder.txt").mkdir()

    targets = project_write_targets(project, ["first.txt", "ci/made.yml"])

    assert {rel: path.relative_to(project.resolve()) for rel, path in targets.items()} == {
        "first.txt": Path("first.txt"),
        "ci/made.yml": Path("ci/made.yml"),
    }
    for rel, problem in (
        ("linked.txt", "is a hard link"),
        ("folder.txt", "is a folder, not a file"),
        ("../outside.txt", "isn't a path inside the project"),
    ):
        with pytest.raises(ProjectWriteRefusedError, match=f"^{re.escape(rel)} {problem}"):
            project_write_targets(project, ["first.txt", rel])
    assert outside.read_bytes() == b"someone else's"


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
