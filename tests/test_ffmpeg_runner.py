from __future__ import annotations

import os
import shutil
import threading
import time
import subprocess

import pytest

from text_audio_video.infrastructure.ffmpeg import FFmpegRunner, ManagedProcess
from text_audio_video.infrastructure.ffmpeg import runner as ffmpeg_runner_module
from text_audio_video.domain.execution import Execution, execution_scope


def _ffmpeg_binary() -> str:
    binary = shutil.which("ffmpeg")
    if not binary:
        pytest.skip("ffmpeg is not available in the test environment")
    return binary


def test_runner_cancels_owned_process() -> None:
    runner = FFmpegRunner(_ffmpeg_binary())
    managed = runner.start(
        [
            "-hide_banner", "-loglevel", "error", "-re",
            "-f", "lavfi", "-i", "color=c=black:s=64x64:r=10",
            "-t", "30", "-f", "null", "-",
        ],
        job_id="test-cancel",
    )
    time.sleep(0.4)
    assert managed.process.poll() is None
    assert runner.terminate("test-cancel") is True
    assert managed.process.poll() is not None
    assert runner.active_job_ids == ()


def test_timeout_respects_execution_job_id_and_leaves_no_process():
    runner = FFmpegRunner(_ffmpeg_binary())
    with execution_scope(Execution("real-job")), pytest.raises(subprocess.TimeoutExpired):
        runner.run(["-v", "error", "-re", "-f", "lavfi", "-i", "color=s=64x64:r=10",
                    "-t", "30", "-f", "null", "-"], job_id="synthetic", timeout=0.2)
    assert runner.active_job_ids == ()


def test_normal_completion_reports_exit_code():
    runner = FFmpegRunner(_ffmpeg_binary())
    result = runner.run(["-version"], job_id="probe", capture_output=True, check=True, timeout=5)
    assert result.returncode == 0
    assert b"ffmpeg version" in result.stdout
    assert not runner.active_job_ids


# --- Security/reliability regression tests: fragility clusters 3A, 5, 6 ---
# Deterministic:
# driven by fake Popen-like objects and threading.Event/Barrier, not sleeps.


def test_duplicate_job_id_kill_wait_does_not_hold_lock(monkeypatch):
    """Cluster 3A: the duplicate-job_id branch used to call process.kill();
    process.wait() with NO timeout while holding self._lock, so a process
    slow to die there stalled every other start()/terminate()/_forget()/
    active_job_ids caller indefinitely. The fix moves the bounded kill/wait
    outside self._lock; this test proves the lock is free for other callers
    while that wait is still in flight."""
    runner = FFmpegRunner("unused-binary")
    monkeypatch.setattr(runner, "_create_job_object", lambda: None)
    runner._active["dup"] = object()  # pre-occupy the key

    entered_wait = threading.Event()
    release = threading.Event()

    class SlowToDiePopen:
        pid = 4242

        def kill(self):
            pass  # simulate a process that ignores/delays the kill signal

        def wait(self, timeout=None):
            entered_wait.set()
            if not release.wait(timeout=timeout):
                raise subprocess.TimeoutExpired(cmd="fake", timeout=timeout or 0)
            return 0

    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: SlowToDiePopen())

    outcome: dict[str, BaseException] = {}

    def run_start() -> None:
        try:
            runner.start([], job_id="dup")
        except RuntimeError as exc:
            outcome["error"] = exc

    t = threading.Thread(target=run_start, daemon=True)
    t.start()
    assert entered_wait.wait(timeout=2), "start() never reached the duplicate-job_id wait()"

    # While the loser's wait() is still blocked, self._lock must be free.
    acquired = runner._lock.acquire(timeout=1)
    assert acquired, "self._lock was held during the duplicate-job_id wait() (cluster 3A regression)"
    runner._lock.release()
    assert runner.active_job_ids == ("dup",)  # doesn't block either

    release.set()
    t.join(timeout=5)
    assert isinstance(outcome.get("error"), RuntimeError)


@pytest.mark.skipif(os.name != "nt", reason="Windows Job Object handle path")
def test_concurrent_terminate_serializes_job_handle_use(monkeypatch):
    """Cluster 5: terminate()'s escalation read of managed.job_handle and
    _forget()'s handle-close used to be unsynchronized, so two concurrent
    terminate() triggers (e.g. a timeout-driven terminate() racing the
    cancellation monitor) could read-then-use a handle value that the other
    thread had just closed. The fix serializes both via managed.terminate_lock.
    This proves only one thread ever executes the escalation body — no
    double TerminateJobObject/CloseHandle call pair on the same managed."""
    runner = FFmpegRunner("unused-binary")
    calls = {"terminate_job": [], "close_handle": []}

    class IgnoresGracefulSignalProc:
        pid = 555

        def __init__(self) -> None:
            self._done = threading.Event()

        def poll(self):
            return None if not self._done.is_set() else -9

        def send_signal(self, sig):
            pass  # ignored: process keeps running past the graceful signal

        def terminate(self):
            pass

        def kill(self):
            self._done.set()

        def wait(self, timeout=None):
            if self._done.wait(timeout=timeout):
                return -9
            raise subprocess.TimeoutExpired(cmd="fake", timeout=timeout or 0)

    proc = IgnoresGracefulSignalProc()
    managed = ManagedProcess(job_id="race", process=proc, job_handle=777)
    runner._active["race"] = managed

    def fake_terminate_job_object(handle, flags):
        calls["terminate_job"].append(handle.value)
        proc.kill()  # simulate the job object actually killing the process
        return 1

    def fake_close_handle(handle):
        calls["close_handle"].append(handle.value)
        return 1

    monkeypatch.setattr(ffmpeg_runner_module._kernel32, "TerminateJobObject", fake_terminate_job_object)
    monkeypatch.setattr(ffmpeg_runner_module._kernel32, "CloseHandle", fake_close_handle)

    barrier = threading.Barrier(2)
    results: list[bool] = []

    def call_terminate() -> None:
        barrier.wait(timeout=5)
        results.append(runner._terminate_managed(managed, grace_period=0.05))

    threads = [threading.Thread(target=call_terminate, daemon=True) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=5)

    assert results == [True, True]
    assert calls["terminate_job"] == [777], "job_handle must be read+used exactly once, never raced"
    assert calls["close_handle"] == [777], "handle must be closed exactly once"
    assert runner._active.get("race") is None


def test_monitor_terminate_is_identity_bound_not_job_id_reused():
    """Cluster 6: batch jobs reuse the same job_id across successive videos
    (application/folders.py). A stale cancellation-monitor thread must never
    resolve `terminate` by re-looking up that job_id string — it must act
    only on the exact ManagedProcess it was created to police, even after a
    newer process has taken over the same job_id key."""
    runner = FFmpegRunner("unused-binary")

    class GracefulProc:
        def __init__(self, pid: int) -> None:
            self.pid = pid
            self._done = threading.Event()
            self.signaled = False

        def poll(self):
            return None if not self._done.is_set() else 0

        def send_signal(self, sig):
            self.signaled = True
            self._done.set()

        def terminate(self):
            self.signaled = True
            self._done.set()

        def kill(self):
            self.signaled = True
            self._done.set()

        def wait(self, timeout=None):
            if self._done.wait(timeout=timeout):
                return 0
            raise subprocess.TimeoutExpired(cmd="fake", timeout=timeout or 0)

    old_proc = GracefulProc(pid=111)
    new_proc = GracefulProc(pid=222)
    old_managed = ManagedProcess(job_id="batch", process=old_proc)
    new_managed = ManagedProcess(job_id="batch", process=new_proc)

    # Simulate: old_managed was already _forget()'d and folders.py's batch
    # reuse pattern registered a new video's process under the same job_id.
    runner._active["batch"] = new_managed

    # A stale monitor thread closed over `old_managed` fires late, per the
    # fixed code path in FFmpegRunner.start's monitor(), which now calls
    # self._terminate_managed(managed) instead of self.terminate(job_id).
    result = runner._terminate_managed(old_managed)

    assert result is True
    assert old_proc.signaled is True
    assert new_proc.signaled is False, "stale monitor must never touch the newer process"
    assert runner._active.get("batch") is new_managed, "the live entry for the new process is untouched"


def test_monitor_thread_cancels_real_process_via_execution_event():
    """Normal-flow regression for cluster 6's fix: the real monitor thread
    spawned by start() under an active Execution must still notice
    execution.cancelled and terminate the exact process it was created for
    (not just when called directly, as in test_runner_cancels_owned_process)."""
    runner = FFmpegRunner(_ffmpeg_binary())
    execution = Execution("monitor-normal")
    with execution_scope(execution):
        managed = runner.start(
            [
                "-hide_banner", "-loglevel", "error", "-re",
                "-f", "lavfi", "-i", "color=c=black:s=64x64:r=10",
                "-t", "30", "-f", "null", "-",
            ],
            job_id="ignored-because-execution-active",
        )
    time.sleep(0.2)
    assert managed.process.poll() is None

    execution.cancelled.set()  # the monitor thread polls this every 50ms

    # Wait for the monitor thread to fully finish (terminate + _forget), not
    # just for process.poll() to flip -- those two happen on the monitor
    # thread with a small gap between them, and polling only the former from
    # this thread would be racy against that gap.
    deadline = time.time() + 5
    while time.time() < deadline and runner.active_job_ids != ():
        time.sleep(0.05)

    assert runner.active_job_ids == (), "monitor thread never finished terminating/forgetting the job"
    assert managed.process.poll() is not None, "monitor thread never terminated the process"
