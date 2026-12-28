"""FFmpeg process ownership and cancellation.

The media pipeline deliberately remains unchanged; this adapter only owns the
external process lifecycle.  On Windows each process is assigned to a Job
Object configured with ``KILL_ON_JOB_CLOSE``.  That gives the engine a hard
boundary: closing the job also closes descendants created by FFmpeg.
"""

from __future__ import annotations

import ctypes
import logging
import os
import signal
import subprocess
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO, Sequence
from ...domain.execution import checkpoint, current_execution

logger = logging.getLogger("text_audio_video.ffmpeg")


@dataclass
class ManagedProcess:
    job_id: str
    process: subprocess.Popen
    job_handle: int | None = None
    monitor_stop: threading.Event = field(default_factory=threading.Event)
    # Serializes every termination/cleanup path for *this* process instance
    # (terminate() escalation, _forget()'s handle close) so a job_handle
    # read-then-use is never interleaved with a concurrent close, and two
    # independent triggers (cancellation monitor, wait()/run() timeout)
    # collapse onto one another instead of racing.
    terminate_lock: threading.RLock = field(default_factory=threading.RLock)

    @property
    def pid(self) -> int:
        return int(self.process.pid)


if os.name == "nt":
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _HANDLE = ctypes.c_void_p
    _CREATE_NEW_PROCESS_GROUP = 0x00000200
    _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
    _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9

    class _BasicLimitInformation(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_longlong),
            ("PerJobUserTimeLimit", ctypes.c_longlong),
            ("LimitFlags", ctypes.c_uint32),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", ctypes.c_uint32),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", ctypes.c_uint32),
            ("SchedulingClass", ctypes.c_uint32),
        ]

    class _IoCounters(ctypes.Structure):
        _fields_ = [(f"value{index}", ctypes.c_ulonglong) for index in range(6)]

    class _ExtendedLimitInformation(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", _BasicLimitInformation),
            ("IoInfo", _IoCounters),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    _kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
    _kernel32.CreateJobObjectW.restype = _HANDLE
    _kernel32.SetInformationJobObject.argtypes = [
        _HANDLE, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32
    ]
    _kernel32.SetInformationJobObject.restype = ctypes.c_int
    _kernel32.AssignProcessToJobObject.argtypes = [_HANDLE, _HANDLE]
    _kernel32.AssignProcessToJobObject.restype = ctypes.c_int
    _kernel32.TerminateJobObject.argtypes = [_HANDLE, ctypes.c_uint32]
    _kernel32.TerminateJobObject.restype = ctypes.c_int
    _kernel32.CloseHandle.argtypes = [_HANDLE]
    _kernel32.CloseHandle.restype = ctypes.c_int
    _kernel32.GetCurrentProcess.argtypes = []
    _kernel32.GetCurrentProcess.restype = _HANDLE


def contain_engine_process_tree() -> int | None:
    """Put the Engine itself in a lifetime Job Object before spawning children.

    Descendants inherit membership at creation, closing the Popen/assignment
    race. The handle intentionally belongs to the OS process lifetime: NEVER
    close it manually while the Engine is alive (that would kill the Engine).
    Per-media Job Objects are nested inside this outer containment boundary.
    """
    if os.name != "nt":
        return None
    handle = FFmpegRunner()._create_job_object()
    if not _kernel32.AssignProcessToJobObject(handle, _kernel32.GetCurrentProcess()):
        error = ctypes.get_last_error()
        _kernel32.CloseHandle(handle)
        raise OSError(error, "Cannot establish Engine process containment")
    return handle


class FFmpegRunner:
    """Own FFmpeg processes by logical job id."""

    def __init__(self, binary: str | Path = "ffmpeg") -> None:
        self.binary = str(binary)
        self._lock = threading.RLock()
        self._active: dict[str, ManagedProcess] = {}

    @property
    def active_job_ids(self) -> tuple[str, ...]:
        with self._lock:
            return tuple(self._active)

    def _create_job_object(self) -> int | None:
        if os.name != "nt":
            return None
        handle = _kernel32.CreateJobObjectW(None, None)
        if not handle:
            raise OSError(ctypes.get_last_error(), "CreateJobObjectW failed")
        limits = _ExtendedLimitInformation()
        limits.BasicLimitInformation.LimitFlags = _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        ok = _kernel32.SetInformationJobObject(
            handle,
            _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
            ctypes.byref(limits),
            ctypes.sizeof(limits),
        )
        if not ok:
            _kernel32.CloseHandle(handle)
            raise OSError(ctypes.get_last_error(), "SetInformationJobObject failed")
        return int(handle)

    def start(
        self,
        args: Sequence[str],
        *,
        job_id: str,
        stdin: int | IO[bytes] | None = subprocess.DEVNULL,
        stdout: int | IO[bytes] | None = subprocess.DEVNULL,
        stderr: int | IO[bytes] | None = None,
    ) -> ManagedProcess:
        checkpoint()
        execution = current_execution.get()
        if execution:
            job_id = execution.job_id
        command = [self.binary, *map(str, args)]
        creationflags = _CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
        handle = self._create_job_object()
        try:
            process = subprocess.Popen(
                command,
                stdin=stdin,
                stdout=stdout,
                stderr=stderr,
                creationflags=creationflags,
                shell=False,
            )
            if handle is not None:
                assigned = _kernel32.AssignProcessToJobObject(
                    handle, ctypes.c_void_p(process._handle)
                )
                if not assigned:
                    process.kill()
                    process.wait(timeout=5)
                    raise OSError(ctypes.get_last_error(), "AssignProcessToJobObject failed")
            managed = ManagedProcess(job_id, process, handle)
            duplicate = False
            with self._lock:
                if job_id in self._active:
                    duplicate = True
                else:
                    self._active[job_id] = managed
            if duplicate:
                # Kill/wait for the loser *outside* self._lock and bounded,
                # like the AssignProcessToJobObject-failure branch above —
                # an unbounded process.wait() held the lock here previously,
                # stalling every other start()/terminate()/_forget()/
                # active_job_ids caller if the process was slow to die.
                process.kill()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    logger.error(
                        "ffmpeg duplicate-job_id process did not exit after kill "
                        "job_id=%s pid=%s", job_id, process.pid,
                    )
                raise RuntimeError(f"job already owns an active process: {job_id}")
            if execution:
                def monitor() -> None:
                    while not managed.monitor_stop.wait(0.05):
                        if execution.cancelled.is_set():
                            # Identity-bound: acts on the exact ManagedProcess
                            # this thread was created to police, never a
                            # later process that reused the same job_id key.
                            self._terminate_managed(managed)
                            return
                threading.Thread(target=monitor, daemon=True, name="media-cancel").start()
            logger.info("ffmpeg started job_id=%s pid=%s", job_id, process.pid)
            return managed
        except Exception:
            if handle is not None:
                _kernel32.CloseHandle(handle)
            raise

    def _close_handle(self, managed: ManagedProcess) -> None:
        if managed.job_handle is not None:
            _kernel32.CloseHandle(ctypes.c_void_p(managed.job_handle))
            managed.job_handle = None

    def _forget(self, managed: ManagedProcess) -> None:
        managed.monitor_stop.set()
        # Serialized against terminate()'s escalation via the same per-managed
        # lock, so a job_handle read-then-use in _terminate_managed can never
        # be interleaved with this handle close.
        with managed.terminate_lock:
            with self._lock:
                if self._active.get(managed.job_id) is managed:
                    self._active.pop(managed.job_id, None)
            self._close_handle(managed)

    def wait(self, managed: ManagedProcess, timeout: float | None = None) -> int:
        try:
            return int(managed.process.wait(timeout=timeout))
        except subprocess.TimeoutExpired:
            self._terminate_managed(managed)
            raise
        finally:
            self._forget(managed)

    def terminate(self, job_id: str, grace_period: float = 1.5) -> bool:
        """Terminate whatever process currently owns ``job_id``.

        Public, string-keyed entry point (used by ``terminate_all`` and any
        external caller that only has a job_id). Internal call sites that
        already hold a ``ManagedProcess`` reference (the cancellation
        monitor, ``wait()``, ``run()``) call ``_terminate_managed`` directly
        so they never act on a *different* process that later reused the
        same job_id key.
        """
        with self._lock:
            managed = self._active.get(job_id)
        if managed is None:
            return True
        return self._terminate_managed(managed, grace_period)

    def _terminate_managed(self, managed: ManagedProcess, grace_period: float = 1.5) -> bool:
        with managed.terminate_lock:
            if managed.process.poll() is not None:
                self._forget(managed)
                return True

            process = managed.process
            job_id = managed.job_id
            logger.info("cancelling ffmpeg job_id=%s pid=%s", job_id, managed.pid)
            try:
                if os.name == "nt":
                    process.send_signal(signal.CTRL_BREAK_EVENT)
                else:
                    process.terminate()
            except (OSError, ValueError):
                pass
            try:
                process.wait(timeout=grace_period)
            except subprocess.TimeoutExpired:
                logger.warning("ffmpeg grace period expired job_id=%s", job_id)
                # Read once, under terminate_lock: cannot race a concurrent
                # _close_handle (which takes the same lock before nulling it).
                job_handle = managed.job_handle
                if job_handle is not None:
                    _kernel32.TerminateJobObject(ctypes.c_void_p(job_handle), 1)
                elif os.name == "nt":
                    # Explicit, argument-list fallback for environments where a
                    # Job Object could not be created.
                    subprocess.run(
                        ["taskkill", "/PID", str(managed.pid), "/T", "/F"],
                        check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    )
                else:
                    process.kill()
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    logger.error("ffmpeg did not exit after forced termination job_id=%s", job_id)
                    return False
            finally:
                self._forget(managed)
            return process.poll() is not None

    def terminate_all(self) -> None:
        for job_id in self.active_job_ids:
            self.terminate(job_id)

    def run_progress(self, args: Sequence[str], *, job_id: str,
                     duration: float, stderr: IO[bytes]) -> subprocess.CompletedProcess:
        """Drain FFmpeg's small progress stream independently of the render thread."""
        execution = current_execution.get()
        command = ["-progress", "pipe:1", "-nostats", *args]
        managed = self.start(command, job_id=job_id, stdout=subprocess.PIPE, stderr=stderr)

        def read_progress() -> None:
            if managed.process.stdout is None:
                return
            for line in managed.process.stdout:
                if execution and line.startswith(b"out_time_us="):
                    try:
                        seconds = int(line.partition(b"=")[2]) / 1_000_000
                    except ValueError:
                        continue
                    execution.progress(min(0.99, seconds / max(duration, 0.001)), "render")

        reader = threading.Thread(target=read_progress, name="ffmpeg-progress", daemon=True)
        reader.start()
        try:
            code = self.wait(managed)
            return subprocess.CompletedProcess([self.binary, *command], code)
        finally:
            reader.join(timeout=5)
            if managed.process.stdout:
                managed.process.stdout.close()

    def run(
        self,
        args: Sequence[str],
        *,
        job_id: str,
        timeout: float | None = None,
        stdout: int | IO[bytes] | None = subprocess.DEVNULL,
        stderr: int | IO[bytes] | None = subprocess.PIPE,
        check: bool = False,
        capture_output: bool = False,
    ) -> subprocess.CompletedProcess:
        if capture_output:
            stdout, stderr = subprocess.PIPE, subprocess.PIPE
        managed = self.start(args, job_id=job_id, stdout=stdout, stderr=stderr)
        try:
            out, err = managed.process.communicate(timeout=timeout)
            returncode = managed.process.returncode
            result = subprocess.CompletedProcess(
                [self.binary, *map(str, args)], returncode, out, err
            )
            if check and returncode:
                raise subprocess.CalledProcessError(returncode, result.args, out, err)
            return result
        except subprocess.TimeoutExpired:
            self._terminate_managed(managed)
            raise
        finally:
            self._forget(managed)
