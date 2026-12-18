"""A computer without uv: the package lock CI makes, installed with pip and served.

Some organisations bar uv on their analysts' laptops, so a project's packages are locked
where uv runs and each laptop installs with pip from ``requirements.lock.txt``
(docs/getting-started/installing-haute.md, "When uv itself is barred"). The two halves run
on different computers, as they do for a pricing team, and the project folder passes
between them:

``lock --dist <dir> --project <dir>``, where uv is (CI's Linux job)
    1. Install the built wheel into a fresh Python 3.14 environment.
    2. ``git init`` and ``haute init`` a workbench project for Azure DevOps and SQL Server
       with uv off PATH, as an analyst's laptop runs it: the project must come out set up
       for CI to make its lock (``requirements_lock = true``) and pinned to the Python
       that ran it.
    3. Point the project at the wheel under test, which no package index holds, and commit.
    4. ``haute ci lock``, the command the project's own CI runs: it must report the commit
       as lacking the lock and leave ``uv.lock`` and ``requirements.lock.txt`` made.

``laptop --project <dir> --python <minor>``, with no uv at all (CI's Windows job)
    1. Refuse to run where uv is on PATH or on another Python than ``--python``.
    2. A new project, by the page's lines: ``git init``, ``python -m venv``,
       ``python -m pip install`` of the wheel, ``python -m haute init``, then
       ``python -m haute serve`` answering.
    3. The laptop's three lines in the project CI locked: ``python -m venv --clear``,
       ``python -m pip install --require-hashes --only-binary=:all:`` from the lock made
       on Linux, then ``python -m haute serve`` answering. A package with no wheel for
       this Python and system fails here.

Each half works in a scratch folder outside any checkout, as init_smoke does and for its
reason (``haute serve`` looks up from the project for a development frontend), and the
project is copied out of it, or into it, whole.

Stdlib-only. The server checks are init_smoke's own.
"""

from __future__ import annotations

import argparse
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

try:
    import scripts.init_smoke as init_smoke
except ModuleNotFoundError:  # Direct ``python scripts/no_uv_install_smoke.py`` execution.
    import init_smoke  # type: ignore[import-not-found,no-redef]

IS_WINDOWS = init_smoke.IS_WINDOWS
SmokeError = init_smoke.SmokeError

LOCK_PYTHON = "3.14"
INSTALL_TIMEOUT_SECONDS = 15 * 60
LOCK_TIMEOUT_SECONDS = 10 * 60
INIT_TIMEOUT_SECONDS = 2 * 60
VENDOR_FOLDER = "vendor"
REQUIREMENTS_LOCK = "requirements.lock.txt"
LAPTOP_INSTALL = ["--require-hashes", "--only-binary=:all:", "-r", REQUIREMENTS_LOCK]
WORKBENCH_INIT = [
    "--workbench",
    "--ci",
    "azure-devops",
    "--host",
    "azure-container-apps",
    "--store",
    "sqlserver",
    "--sign-in",
    "entra",
]


def _log(message: str) -> None:
    print(f"[no-uv-smoke] {message}", flush=True)


def _run(name: str, cmd: list[str], *, cwd: Path, timeout: float, env: dict[str, str]) -> int:
    _log(f"{name}: {' '.join(cmd)}")
    started = time.monotonic()
    code = subprocess.run(cmd, cwd=cwd, env=env, timeout=timeout, check=False).returncode
    _log(f"{name}: exit {code} ({time.monotonic() - started:.1f}s)")
    return code


def _step(name: str, cmd: list[str], *, cwd: Path, timeout: float, env: dict[str, str]) -> None:
    if _run(name, cmd, cwd=cwd, timeout=timeout, env=env) != 0:
        raise SmokeError(f"{name} failed")


def _venv_python(venv: Path) -> Path:
    return venv / ("Scripts/python.exe" if IS_WINDOWS else "bin/python")


def _without_uv(env: dict[str, str]) -> dict[str, str]:
    """*env* with every PATH folder that holds a uv taken out, so a command run with it
    finds none, as on a laptop where uv is barred."""
    kept = [
        folder
        for folder in env.get("PATH", "").split(os.pathsep)
        if folder and shutil.which("uv", path=folder) is None
    ]
    cleared = {**env, "PATH": os.pathsep.join(kept)}
    if shutil.which("uv", path=cleared["PATH"]) is not None:
        raise SmokeError("uv is still on the PATH built to leave it out")
    return cleared


def _the_wheel(folder: Path) -> Path:
    wheels = sorted(folder.glob("haute-*.whl"))
    if len(wheels) != 1:
        raise SmokeError(f"{folder} holds {len(wheels)} haute wheels, not one")
    return wheels[0].resolve()


def _set_up_without_uv(project: Path, minor: str) -> None:
    """Refuse a project ``haute init`` did not set up as a computer without uv needs."""
    settings = (project / "haute.toml").read_text(encoding="utf-8")
    if "requirements_lock = true" not in settings:
        raise SmokeError("haute init, run without uv, did not set requirements_lock = true")
    pinned = (project / ".python-version").read_text(encoding="utf-8").strip()
    if pinned != minor:
        raise SmokeError(f"haute init pinned Python {pinned!r}, not the {minor} that ran it")


def _probe(project: Path) -> None:
    """The file init_smoke's endpoint check lists through ``/api/files``."""
    data = project / "files" / "data"
    data.mkdir(parents=True, exist_ok=True)
    (data / "init_smoke_probe.json").write_text('{"probe": true}\n', encoding="utf-8")


def _serve_and_check(python: Path, project: Path, log_path: Path, env: dict[str, str]) -> None:
    """``python -m haute serve`` from *project*, answering as init_smoke requires, then
    stopped cleanly. The launcher ``haute.exe`` is never used: application control often
    blocks it, so the page's lines do not."""
    port = init_smoke._free_port()
    base_url = f"http://127.0.0.1:{port}"
    # Each server is asked afresh: a cookie from the one before would not be tokenless.
    init_smoke._COOKIE_JAR.clear()
    serve_env = {**env, "HAUTE_LOCAL_SESSION_TOKEN": secrets.token_urlsafe(24)}
    serve_env.pop("HAUTE_DISABLE_LOCAL_SESSION_AUTH", None)
    serve_env.pop("HAUTE_TRUSTED_HOSTS", None)
    _log(f"python -m haute serve on {base_url}")
    # Named by its literal, as init_smoke does: mypy checks a platform's own names by it.
    if sys.platform == "win32":
        creationflags = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        creationflags = 0
    with log_path.open("wb") as log_file:
        server = subprocess.Popen(
            [str(python), "-m", "haute", "serve", "--no-browser", "--port", str(port)],
            cwd=project,
            env=serve_env,
            stdout=log_file,
            stderr=subprocess.STDOUT,
            creationflags=creationflags,
        )
        try:
            init_smoke._wait_until_ready(base_url, server)
            init_smoke._check_endpoints(base_url)
            init_smoke._stop_server(server, log_path)
        except Exception:
            init_smoke.kill_process_tree(server)
            init_smoke._dump_server_log(log_path)
            raise


def make_lock(dist: Path, kept: Path, scratch: Path) -> None:
    wheel = _the_wheel(dist)
    if kept.exists():
        raise SmokeError(f"{kept} is already there: the lock half makes it")
    project = scratch / "project"
    env = os.environ.copy()
    venv = scratch / "venv"
    _step(
        "uv venv",
        ["uv", "venv", "--python", LOCK_PYTHON, str(venv)],
        cwd=scratch,
        timeout=INSTALL_TIMEOUT_SECONDS,
        env=env,
    )
    python = _venv_python(venv)
    _step(
        "install the wheel",
        ["uv", "pip", "install", "--python", str(python), str(wheel)],
        cwd=scratch,
        timeout=INSTALL_TIMEOUT_SECONDS,
        env=env,
    )

    project.mkdir()
    _step("git init", ["git", "init", "-q"], cwd=project, timeout=INIT_TIMEOUT_SECONDS, env=env)
    _step(
        "haute init without uv",
        [str(python), "-m", "haute", "init", *WORKBENCH_INIT],
        cwd=project,
        timeout=INIT_TIMEOUT_SECONDS,
        env=_without_uv(env),
    )
    _set_up_without_uv(project, LOCK_PYTHON)

    vendor = project / VENDOR_FOLDER
    vendor.mkdir()
    shutil.copy2(wheel, vendor / wheel.name)
    with (project / "pyproject.toml").open("a", encoding="utf-8", newline="\n") as pyproject:
        pyproject.write(
            "\n# This check only: the build under test, which no package index holds.\n"
            "[tool.uv.sources]\n"
            f'haute = {{ path = "{VENDOR_FOLDER}/{wheel.name}" }}\n'
        )
    _probe(project)
    _step("git add", ["git", "add", "-A"], cwd=project, timeout=INIT_TIMEOUT_SECONDS, env=env)
    _step(
        "git commit",
        [
            "git",
            "-c",
            "user.name=no-uv-smoke",
            "-c",
            "user.email=no-uv-smoke@example.invalid",
            "-c",
            "core.hooksPath=/dev/null",
            "commit",
            "-q",
            "-m",
            "A new project, not yet locked",
        ],
        cwd=project,
        timeout=INIT_TIMEOUT_SECONDS,
        env=env,
    )

    code = _run(
        "haute ci lock",
        [str(python), "-m", "haute", "ci", "lock"],
        cwd=project,
        timeout=LOCK_TIMEOUT_SECONDS,
        env=env,
    )
    if code != 1:
        raise SmokeError(
            f"haute ci lock exited {code}: a commit without the lock is exit 1, the lock made"
        )
    lock = project / REQUIREMENTS_LOCK
    if not (project / "uv.lock").is_file() or not lock.is_file():
        raise SmokeError(f"haute ci lock left no uv.lock and {REQUIREMENTS_LOCK}")
    made = lock.read_text(encoding="utf-8")
    if f"{VENDOR_FOLDER}/{wheel.name}" not in made or "--hash=sha256:" not in made:
        raise SmokeError(f"{REQUIREMENTS_LOCK} does not name the wheel with its hash")
    _log(f"{REQUIREMENTS_LOCK} made: {made.count('--hash=sha256:')} hashes")
    shutil.copytree(project, kept)


def _new_project(wheel: Path, minor: str, scratch: Path, env: dict[str, str]) -> None:
    """The page's "Starting a new project without uv", the wheel standing for the release."""
    project = scratch / "new-project"
    project.mkdir()
    _step("git init", ["git", "init", "-q"], cwd=project, timeout=INIT_TIMEOUT_SECONDS, env=env)
    _step(
        "python -m venv",
        [sys.executable, "-m", "venv", ".venv"],
        cwd=project,
        timeout=INSTALL_TIMEOUT_SECONDS,
        env=env,
    )
    python = _venv_python(project / ".venv")
    _step(
        "python -m pip install haute",
        [str(python), "-m", "pip", "install", str(wheel)],
        cwd=project,
        timeout=INSTALL_TIMEOUT_SECONDS,
        env=env,
    )
    _step(
        "python -m haute init",
        [str(python), "-m", "haute", "init", "--automated", "--target", "databricks"],
        cwd=project,
        timeout=INIT_TIMEOUT_SECONDS,
        env=env,
    )
    _set_up_without_uv(project, minor)
    _probe(project)
    _serve_and_check(python, project, scratch / "new-project-serve.log", env)
    _log("a new project started without uv serves")


def _locked_project(kept: Path, scratch: Path, env: dict[str, str]) -> None:
    """The page's "Each laptop": the three lines, in the project CI locked."""
    project = scratch / "locked-project"
    shutil.copytree(kept, project)
    _step(
        "python -m venv --clear",
        [sys.executable, "-m", "venv", "--clear", ".venv"],
        cwd=project,
        timeout=INSTALL_TIMEOUT_SECONDS,
        env=env,
    )
    python = _venv_python(project / ".venv")
    _step(
        "python -m pip install from the lock",
        [str(python), "-m", "pip", "install", *LAPTOP_INSTALL],
        cwd=project,
        timeout=INSTALL_TIMEOUT_SECONDS,
        env=env,
    )
    _serve_and_check(python, project, scratch / "locked-project-serve.log", env)
    _log("the project CI locked installs with pip and serves")


def laptop(project: Path, minor: str, scratch: Path) -> None:
    found = shutil.which("uv")
    if found is not None:
        raise SmokeError(f"uv is on PATH ({found}): this check stands for a computer without it")
    running = f"{sys.version_info.major}.{sys.version_info.minor}"
    if running != minor:
        raise SmokeError(f"this is Python {running}, and the check is of Python {minor}")
    if not (project / REQUIREMENTS_LOCK).is_file():
        raise SmokeError(f"{project} holds no {REQUIREMENTS_LOCK}: run the lock half first")
    env = os.environ.copy()
    _new_project(_the_wheel(project / VENDOR_FOLDER), minor, scratch, env)
    _locked_project(project, scratch, env)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    halves = parser.add_subparsers(dest="half", required=True)
    lock = halves.add_parser("lock", help="Make a project and its package lock, where uv is.")
    lock.add_argument("--dist", type=Path, required=True, help="The folder the wheel is in.")
    lock.add_argument("--project", type=Path, required=True, help="The folder to make.")
    on_laptop = halves.add_parser("laptop", help="Install and serve with pip alone.")
    on_laptop.add_argument("--project", type=Path, required=True, help="The lock half's folder.")
    on_laptop.add_argument("--python", required=True, help="The Python this runs on, as 3.14.")
    args = parser.parse_args()

    # Outside any checkout and in its long form, as init_smoke's scratch is and for its reasons.
    scratch = Path(tempfile.mkdtemp(prefix="haute-no-uv-smoke-")).resolve()
    started = time.monotonic()
    try:
        if args.half == "lock":
            make_lock(args.dist.resolve(), args.project.resolve(), scratch)
        else:
            laptop(args.project.resolve(), args.python, scratch)
    except Exception as error:
        # Broad on purpose, as init_smoke's: whatever failed, the verdict is FAIL.
        _log(f"FAIL: {error!r}")
        return 1
    finally:
        init_smoke._cleanup_scratch(scratch)
    _log(f"{args.half} half ok ({time.monotonic() - started:.1f}s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
