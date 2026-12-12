"""Contained project-relative paths shared by recovery, locking and the editor's writes of a
project's own files (:func:`write_project_files`)."""

from __future__ import annotations

import os
import stat
from collections.abc import Callable, Collection, Iterable, Mapping
from pathlib import Path
from typing import Literal, TypeVar

from haute._config_io import is_windows_reserved_filename
from haute._file_ops import atomic_replace_files, literal_path
from haute._pipeline_repair import PipelineRepairError
from haute._sandbox import contained_path
from haute.errors import PathOutsideProjectError

MAX_ARTIFACT_BYTES = 16 * 1024 * 1024

_T = TypeVar("_T")

#: Which rule a project-relative path breaks: not an ordinary relative name, a link or
#: junction on the way, a multiply linked file, something other than a file or folder, or a
#: path that leaves the root.
PathProblem = Literal["not_ordinary", "link", "multiply_linked", "not_a_file", "outside"]

#: Why a path a write goes through is refused, after the path it names.
PATH_PROBLEMS: dict[PathProblem, str] = {
    "not_ordinary": "isn't a path inside the project, named from its folder",
    "link": "is reached through a link or junction",
    "multiply_linked": "is a hard link to another file, which a write would change too",
    "not_a_file": "isn't an ordinary file or folder",
    "outside": "is outside the project",
}

_RECOVERY_REFUSALS: dict[PathProblem, str] = {
    "not_ordinary": "Recovery requires an ordinary project-relative artifact path.",
    "link": "Recovery cannot operate through a symlink or directory junction.",
    "multiply_linked": "Recovery cannot replace a multiply linked artifact.",
    "not_a_file": "Recovery artifacts must be ordinary files.",
    "outside": "Recovery artifact is outside the project.",
}


def conflict(message: str, code: str = "recovery_conflict") -> PipelineRepairError:
    return PipelineRepairError(code, message)


def ordinary_path_problem(
    root: Path, relative: str, *, private: bool = False, any_name: bool = False
) -> tuple[Path, PathProblem | None]:
    """Resolve *relative* under *root* and report the first rule it breaks, if any.

    Rejects traversal and filesystem aliases, including Windows reparse points. Callers
    word the refusal themselves. With *any_name*, for a file already there that a Files
    panel lists and is asked to delete, a name no file should be given is taken as it
    is: a device name, one ending with a dot or a space, and off Windows, where it names
    no stream, a colon.
    """
    root = root.resolve()
    rel = Path(relative)
    if (
        not relative
        or "\x00" in relative
        or rel.is_absolute()
        or rel.drive
        or any(part == ".." or part.casefold() == ".git" for part in rel.parts)
        or (
            not any_name
            and any(
                part.endswith((".", " ")) or is_windows_reserved_filename(part)
                for part in rel.parts
            )
        )
        or (not private and any(part.casefold() == ".haute" for part in rel.parts))
        or (":" in relative and (not any_name or os.name == "nt"))
    ):
        return root, "not_ordinary"
    current = root
    for part in rel.parts:
        current = current / part
        try:
            # Taken literally: a name ending with a dot or a space is found as it is.
            info = (literal_path(current) if any_name else current).lstat()
        except (FileNotFoundError, NotADirectoryError):
            # Not there yet, or under a file (POSIX reports that as ENOTDIR, Windows as
            # not found): the caller refuses what it cannot create.
            continue
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            return current, "link"
        if stat.S_ISREG(info.st_mode) and info.st_nlink > 1:
            return current, "multiply_linked"
        if not stat.S_ISREG(info.st_mode) and not stat.S_ISDIR(info.st_mode):
            return current, "not_a_file"
    try:
        contained_path(root, current)
    except PathOutsideProjectError:
        return current, "outside"
    return current, None


def safe_path(root: Path, relative: str, *, private: bool = False) -> Path:
    """Reject traversal and filesystem aliases, including Windows reparse points."""
    path, problem = ordinary_path_problem(root, relative, private=private)
    if problem is not None:
        raise conflict(_RECOVERY_REFUSALS[problem])
    return path


class ProjectWriteRefusedError(Exception):
    """A project file a write names is no ordinary file of the project's: said with its
    path, before anything is written."""


def project_write_targets(root: Path, paths: Iterable[str]) -> dict[str, Path]:
    """Each of *paths*, a file's path from *root* that a write replaces, makes or removes,
    resolved under the project's path rules (:func:`ordinary_path_problem`); a folder where
    the file would be is refused too. Raises :class:`ProjectWriteRefusedError` for the first
    one that breaks a rule."""
    targets: dict[str, Path] = {}
    for relative in paths:
        path, problem = ordinary_path_problem(root, relative)
        if problem is not None:
            raise ProjectWriteRefusedError(f"{relative} {PATH_PROBLEMS[problem]}.")
        if path.is_dir():
            raise ProjectWriteRefusedError(f"{relative} is a folder, not a file.")
        targets[relative] = path
    return targets


def write_project_files(
    root: Path, writes: Mapping[str, bytes], removes: Collection[str] = ()
) -> None:
    """Write each of *writes*, its bytes by its path from *root*, and remove each of
    *removes*: every one or none, the one path the editor's writes of a project's own files
    take.

    Every path is held to the project's rules first (:func:`project_write_targets`), so a
    link or junction, a hard link to a file outside, or a path leading out is refused with
    nothing written. The files are then published together
    (:func:`~haute._file_ops.atomic_replace_files`): a write that fails part way, such as a
    file another program holds open on Windows, puts every file back and raises.
    """
    targets = project_write_targets(root, [*writes, *removes])
    for relative in writes:
        targets[relative].parent.mkdir(parents=True, exist_ok=True)
    atomic_replace_files(
        [(targets[relative], data) for relative, data in writes.items()],
        [targets[relative] for relative in removes],
    )


def write_project_files_recorded(
    root: Path,
    writes: Mapping[str, bytes],
    removes: Collection[str],
    record: Callable[[], _T],
) -> _T:
    """:func:`write_project_files`, then *record* (the save that records them): when *record*
    raises, every file is put back as it was before the write, all or none, and the error is
    raised. So a write is never left on disk unrecorded, where a retry would no longer see
    what it had to do."""
    targets = project_write_targets(root, [*writes, *removes])
    before = {
        relative: path.read_bytes() if path.is_file() else None
        for relative, path in targets.items()
    }
    write_project_files(root, writes, removes)
    try:
        return record()
    except BaseException as exc:
        try:
            write_project_files(
                root,
                {relative: data for relative, data in before.items() if data is not None},
                removes=[
                    relative
                    for relative, data in before.items()
                    if data is None and targets[relative].exists()
                ],
            )
        except BaseException as restore_exc:
            exc.add_note(f"The files written could not be put back: {restore_exc}")
        raise


def read_artifact(root: Path, relative: str) -> bytes | None:
    path = safe_path(root, relative)
    if not path.exists():
        return None
    if not path.is_file() or path.stat().st_size > MAX_ARTIFACT_BYTES:
        raise conflict("Recovery artifact is not a file or exceeds the 16 MiB limit.")
    raw = path.read_bytes()
    if len(raw) > MAX_ARTIFACT_BYTES:
        raise conflict("Recovery artifact exceeds the 16 MiB limit.")
    return raw
