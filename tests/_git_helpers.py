"""Shared git helpers for test_git.py and test_git_routes.py."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest


def git_run(cwd: Path, *args: str, check: bool = True) -> str:
    """Run a raw git command for test setup and return its stripped stdout.

    A failure raises at the call with git's stderr, so a broken ``init`` or
    ``commit`` in fixture setup is not first seen as an unrelated assertion.
    ``check=False`` is for a query whose non-zero exit is its answer, such as
    ``rev-parse --verify`` of a missing ref.
    """
    result = subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
    )
    if check and result.returncode != 0:
        raise RuntimeError(
            f"git {' '.join(args)} failed in {cwd} (exit {result.returncode}): "
            f"{result.stderr.strip() or result.stdout.strip()}"
        )
    return result.stdout.strip()


def init_repo(path: Path, *, user: str = "Test User") -> Path:
    """Create a fresh git repo with an initial commit on 'main'."""
    git_run(path, "init", "-b", "main")
    git_run(path, "config", "user.name", user)
    git_run(path, "config", "user.email", "test@example.com")
    (path / "README.md").write_text("# Test\n")
    git_run(path, "add", ".")
    git_run(path, "commit", "-m", "Initial commit")
    return path


# A pre-commit hook in the shape of the one `haute init` scaffolds: it rewrites each staged
# Python file on disk and stages it again, so the commit holds the hook's bytes.
REWRITING_PRE_COMMIT_HOOK = """#!/bin/sh
for f in $(git diff --cached --name-only --diff-filter=ACM -- '*.py'); do
  printf '# formatted\\n' >> "$f"
  git add "$f"
done
"""


#: What the hook :func:`without_uv` makes prints, and exits with, when it still finds uv.
UV_STILL_FOUND = 97
#: What the ``ruff`` :func:`without_uv` puts on PATH prints when anything runs it.
RUFF_RAN = "no-uv test: ruff ran"


def without_uv(repository: Path, hook: str) -> str:
    """*hook*, a pre-commit hook's text, as it runs on a computer with no uv: after its first
    line, PATH is narrowed to a folder in *repository*'s ``.git`` holding a ``git`` that runs
    this git by its absolute path and a ``ruff`` that prints :data:`RUFF_RAN` and fails, and
    the hook exits :data:`UV_STILL_FOUND` if ``command -v uv`` still finds one. The rest of
    *hook* runs as written.

    It does not depend on uv living apart from git or sh: neither is reached through PATH.
    The folder is named from the hook's working directory, the repository's top level, in the
    hook's own shell's form, since Git for Windows' sh takes no ``C:`` in PATH."""
    import shutil

    folder = repository / ".git" / "no-uv-bin"
    folder.mkdir(parents=True, exist_ok=True)
    git = shutil.which("git")
    assert git is not None
    scripts = {
        "git": f'#!/bin/sh\nexec "{Path(git).as_posix()}" "$@"\n',
        "ruff": f'#!/bin/sh\necho "{RUFF_RAN}" >&2\nexit 98\n',
    }
    for name, script in scripts.items():
        (folder / name).write_text(script, encoding="utf-8", newline="\n")
        (folder / name).chmod(0o755)
    shebang, rest = hook.split("\n", 1)
    narrowed = (
        'PATH="$(pwd)/.git/no-uv-bin"\n'
        "if command -v uv >/dev/null 2>&1; then\n"
        f'    echo "no-uv test: uv is still on PATH" >&2\n    exit {UV_STILL_FOUND}\nfi\n'
    )
    return f"{shebang}\n{narrowed}{rest}"


def install_hook(repository: Path, name: str, script: str) -> Path:
    """Install *script* as the repository's *name* hook (``pre-commit``, ``commit-msg``)."""
    hook = repository / ".git" / "hooks" / name
    hook.parent.mkdir(parents=True, exist_ok=True)
    hook.write_text(script, encoding="utf-8", newline="\n")
    hook.chmod(0o755)
    return hook


def untrusted_folder(monkeypatch: pytest.MonkeyPatch, scratch: Path) -> None:
    """Make git treat every repository as owned by another account, as on a network share
    (git's own ``GIT_TEST_ASSUME_DIFFERENT_OWNER``), with the user's and the system's git
    settings set aside: a CI runner trusts every folder there (``safe.directory = *``), and
    an identity there would hide that git reads none of the repository's own settings."""
    empty = scratch / "empty-gitconfig"
    empty.write_text("", encoding="utf-8")
    monkeypatch.setenv("GIT_TEST_ASSUME_DIFFERENT_OWNER", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(empty))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
