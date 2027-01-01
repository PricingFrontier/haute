"""A command run with every process it starts, all of them ended together at a deadline.

A tool Haute runs often starts another: git its transport (ssh, a credential helper), the
Azure CLI's batch file its Python. ``subprocess.run`` ends only the process it started at
its timeout and then waits, with no deadline, for output pipes a child still holds open, so
the timeout bounds nothing. :func:`run_process_tree` is the one place that deadline is kept
for the chokepoints that need it (``haute._git_core``, ``haute._ci_pipeline``): each still
owns its tool's arguments, environment and errors (docs/PLATFORM_DIVERGENCE.md §3).
"""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

# How long a killed command's output pipes are drained before they are abandoned to a
# process that left the group and still holds them.
_KILLED_DRAIN_SECONDS = 5.0
# How often a command that may be ended early is looked at.
_LOOKED_EVERY_SECONDS = 0.2


class ProcessEndedError(Exception):
    """A command killed before its deadline, since the caller no longer wanted it."""


def run_process_tree(
    cmd: list[str],
    *,
    cwd: Path,
    env: dict[str, str] | None,
    timeout: float | None,
    input: bytes | None = None,
    ended: Callable[[], bool] | None = None,
) -> subprocess.CompletedProcess[bytes]:
    """Run *cmd* with every process it starts, killed together at *timeout*: no stdin, or
    *input* written to it and then closed (``git credential fill`` reads its question there).

    Ending the command alone would leave a child running and holding the output pipes
    open, and the pipes cannot be closed under Windows' reader threads. On POSIX the
    processes share a new session, which also leaves them no terminal to ask for a
    password on, and its process group is killed. On Windows the command starts suspended
    and joins a job object before it runs, so every process it starts belongs to the job
    whatever becomes of its parent, and the job is terminated.

    At *timeout* ``subprocess.TimeoutExpired`` is raised once the processes are killed, and as
    soon as *ended* answers true :class:`ProcessEndedError`, the processes killed as well; a
    command that cannot start, or that the job cannot hold, raises ``OSError``.
    """
    stdin = subprocess.DEVNULL if input is None else subprocess.PIPE
    if sys.platform == "win32":
        import psutil

        process = subprocess.Popen(
            cmd,
            stdin=stdin,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=cwd,
            env=env,
            creationflags=_CREATE_SUSPENDED,
        )
        job = None
        try:
            job = _job_holding(process.pid)
            psutil.Process(process.pid).resume()
        except BaseException:
            process.kill()
            process.communicate()
            if job is not None:
                _kernel32.CloseHandle(job)
            raise
        try:
            return _communicate_until(
                process, timeout, input, ended, kill=lambda: _kernel32.TerminateJobObject(job, 1)
            )
        finally:
            _kernel32.CloseHandle(job)
    process = subprocess.Popen(
        cmd,
        stdin=stdin,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=cwd,
        env=env,
        start_new_session=True,
    )
    return _communicate_until(process, timeout, input, ended, kill=lambda: _kill_session(process))


def _communicate_until(
    process: subprocess.Popen[bytes],
    timeout: float | None,
    input: bytes | None,
    ended: Callable[[], bool] | None,
    kill: Callable[[], object],
) -> subprocess.CompletedProcess[bytes]:
    """*process*'s output and exit, *input* written to it first, or at *timeout*, or once
    *ended*, its processes killed and the pipes drained."""
    with process:
        try:
            if ended is None:
                stdout, stderr = process.communicate(input=input, timeout=timeout)
            else:
                stdout, stderr = _communicate_unless(process, timeout, input, ended)
        except (subprocess.TimeoutExpired, ProcessEndedError):
            kill()
            with contextlib.suppress(subprocess.TimeoutExpired):
                process.communicate(timeout=_KILLED_DRAIN_SECONDS)
            raise
    return subprocess.CompletedProcess(process.args, process.returncode, stdout, stderr)


def _communicate_unless(
    process: subprocess.Popen[bytes],
    timeout: float | None,
    input: bytes | None,
    ended: Callable[[], bool],
) -> tuple[bytes, bytes]:
    """``communicate``, given up once *ended*. It may be called again after a timeout and
    loses no output, but takes its input only the first time."""
    deadline = None if timeout is None else time.monotonic() + timeout
    while True:
        left = _LOOKED_EVERY_SECONDS
        if deadline is not None:
            left = max(0.0, min(left, deadline - time.monotonic()))
        try:
            return process.communicate(input=input, timeout=left)
        except subprocess.TimeoutExpired:
            if ended():
                raise ProcessEndedError from None
            if deadline is not None and time.monotonic() >= deadline:
                raise
        input = None


def _kill_session(process: subprocess.Popen[bytes]) -> None:
    """Kill a timed-out POSIX command's process group, every process it started."""
    if sys.platform != "win32":
        # A member that cannot be signalled must not hide the timeout itself.
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(process.pid, signal.SIGKILL)


if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _CREATE_SUSPENDED = 0x00000004
    _PROCESS_SET_QUOTA = 0x0100
    _PROCESS_TERMINATE = 0x0001

    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _kernel32.CreateJobObjectW.argtypes = (wintypes.LPVOID, wintypes.LPCWSTR)
    _kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    _kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    _kernel32.OpenProcess.restype = wintypes.HANDLE
    _kernel32.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
    _kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
    _kernel32.TerminateJobObject.argtypes = (wintypes.HANDLE, wintypes.UINT)
    _kernel32.TerminateJobObject.restype = wintypes.BOOL
    _kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    _kernel32.CloseHandle.restype = wintypes.BOOL

    def _job_holding(pid: int) -> int:
        """A new job object holding process *pid*, still suspended, and so everything it
        will start. It is not killed when the handle closes: a credential cache git starts
        may outlive the command."""
        job = _kernel32.CreateJobObjectW(None, None)
        if not job:
            raise ctypes.WinError(ctypes.get_last_error())
        handle = _kernel32.OpenProcess(_PROCESS_SET_QUOTA | _PROCESS_TERMINATE, False, pid)
        assigned = bool(handle) and bool(_kernel32.AssignProcessToJobObject(job, handle))
        error = ctypes.get_last_error()
        if handle:
            _kernel32.CloseHandle(handle)
        if not assigned:
            _kernel32.CloseHandle(job)
            raise ctypes.WinError(error)
        return int(job)
