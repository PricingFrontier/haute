"""The no-uv check means what it says: no uv, the Python named, a project set up for it.

``scripts/no_uv_install_smoke.py`` stands for a laptop where uv is barred. Its installs
and its serving run in CI alone (``package-smoke`` and ``no-uv-laptop``); these hold the
refusals that keep those runs honest, which a green job would otherwise hide.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

import pytest

from scripts import no_uv_install_smoke as smoke


def _a_uv_in(folder: Path) -> Path:
    """*folder* made, holding a file every system finds as ``uv``."""
    folder.mkdir()
    program = folder / ("uv.exe" if sys.platform == "win32" else "uv")
    program.write_bytes(b"")
    program.chmod(0o755)
    return folder


def test_the_path_built_to_leave_uv_out_keeps_every_other_folder(tmp_path: Path) -> None:
    with_uv = _a_uv_in(tmp_path / "with-uv")
    plain = tmp_path / "plain"
    plain.mkdir()
    env = {"PATH": os.pathsep.join([str(plain), str(with_uv)]), "OTHER": "kept"}
    assert shutil.which("uv", path=env["PATH"]) is not None

    cleared = smoke._without_uv(env)

    assert cleared == {"PATH": str(plain), "OTHER": "kept"}
    assert env["PATH"].endswith(str(with_uv))


def test_the_laptop_half_refuses_to_run_where_uv_is(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATH", str(_a_uv_in(tmp_path / "with-uv")))
    minor = f"{sys.version_info.major}.{sys.version_info.minor}"

    with pytest.raises(smoke.SmokeError, match="uv is on PATH"):
        smoke.laptop(tmp_path / "project", minor, tmp_path)


def test_the_laptop_half_refuses_another_python_than_the_one_named(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))

    with pytest.raises(smoke.SmokeError, match="the check is of Python 2.7"):
        smoke.laptop(tmp_path / "project", "2.7", tmp_path)


def test_the_laptop_half_refuses_a_project_the_lock_half_did_not_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))
    minor = f"{sys.version_info.major}.{sys.version_info.minor}"
    project = tmp_path / "project"
    project.mkdir()

    with pytest.raises(smoke.SmokeError, match="holds no requirements.lock.txt"):
        smoke.laptop(project, minor, tmp_path)


@pytest.mark.parametrize(
    ("settings", "pinned", "refusal"),
    [
        ('[ci]\nprovider = "github"\n', "3.14\n", "did not set requirements_lock = true"),
        ("[ci]\nrequirements_lock = true\n", "3.12\n", "pinned Python '3.12', not the 3.14"),
    ],
)
def test_a_project_not_set_up_for_a_computer_without_uv_is_refused(
    tmp_path: Path, settings: str, pinned: str, refusal: str
) -> None:
    (tmp_path / "haute.toml").write_text(settings, encoding="utf-8")
    (tmp_path / ".python-version").write_text(pinned, encoding="utf-8")

    with pytest.raises(smoke.SmokeError, match=refusal):
        smoke._set_up_without_uv(tmp_path, "3.14")


def test_a_project_set_up_for_a_computer_without_uv_passes(tmp_path: Path) -> None:
    (tmp_path / "haute.toml").write_text("[ci]\nrequirements_lock = true\n", encoding="utf-8")
    (tmp_path / ".python-version").write_text("3.14\n", encoding="utf-8")

    smoke._set_up_without_uv(tmp_path, "3.14")


@pytest.mark.parametrize(
    "names", [[], ["haute-1.0.0-py3-none-any.whl", "haute-1.0.1-py3-none-any.whl"]]
)
def test_a_folder_without_exactly_one_wheel_is_refused(tmp_path: Path, names: list[str]) -> None:
    for name in names:
        (tmp_path / name).write_bytes(b"")
    (tmp_path / "haute-1.0.0.tar.gz").write_bytes(b"")

    with pytest.raises(smoke.SmokeError, match=f"holds {len(names)} haute wheels, not one"):
        smoke._the_wheel(tmp_path)


def test_the_lock_half_refuses_to_write_over_a_folder(tmp_path: Path) -> None:
    (tmp_path / "haute-1.0.0-py3-none-any.whl").write_bytes(b"")
    kept = tmp_path / "project"
    kept.mkdir()

    with pytest.raises(smoke.SmokeError, match="is already there"):
        smoke.make_lock(tmp_path, kept, tmp_path / "scratch")
