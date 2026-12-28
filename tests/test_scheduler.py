import json
import subprocess
import threading
import time

import pytest

from text_audio_video.domain.execution import checkpoint
from text_audio_video.application.scheduler import Scheduler
from text_audio_video.domain.jobs import AutomatedJobRequest, Job, JobStatus, parse_request


def eventually(predicate):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError("State did not converge")


@pytest.mark.parametrize("state", [JobStatus.COMPLETED, JobStatus.CANCELLED, JobStatus.FAILED])
def test_terminal_states_cannot_restart(state):
    job = Job("id", AutomatedJobRequest("folder"), state)
    with pytest.raises(ValueError, match="transition"):
        job.transition(JobStatus.RUNNING)


@pytest.mark.parametrize("kind,payload", [
    ("unknown", {"folder": "x"}), ("manual", {"image": None, "text": "x"}),
    ("manual", {"image": "x", "text": ""}), ("automated", {"folder": " "}),
    ("automated", {"folder": "x", "text_mode": "invalid"}),
    ("automated", {"folder": "x", "surprise": True}),
])
def test_invalid_requests_rejected(kind, payload):
    with pytest.raises(ValueError):
        parse_request(kind, payload)


@pytest.mark.parametrize("contents", [
    "",
    "not json at all {{{",
    '{"incomplete": ',
    "null",
    '[{"job_id": "x"}]',  # missing required fields (kind/request/status/progress/stage/error/outputs)
    '[{"job_id": "x", "kind": "automated", "request": {"folder": "f"}, "status": "not-a-real-status", "progress": 0, "stage": "s", "error": null, "outputs": []}]',
])
def test_corrupt_queue_state_json_starts_with_an_empty_queue_instead_of_crashing(tmp_path, contents):
    (tmp_path / "queue.json").write_text(contents, encoding="utf-8")
    scheduler = Scheduler(lambda request: [], lambda *a, **k: None, tmp_path / "queue.json")
    try:
        assert scheduler.jobs == {}
        # Still fully usable after falling back to an empty queue.
        job = scheduler.add(AutomatedJobRequest("A"))
        scheduler.start(job.job_id)
        eventually(lambda: job.status == JobStatus.COMPLETED)
    finally:
        scheduler.shutdown()


def test_fifo_add_while_running_cancel_pending_and_retry(tmp_path):
    entered = threading.Event()
    release = threading.Event()
    executed = []

    def run(request):
        executed.append(request.folder)
        entered.set()
        assert release.wait(3)
        return [request.folder + ".mp4"]

    scheduler = Scheduler(run, lambda *a, **k: None, tmp_path / "queue.json")
    try:
        a = scheduler.add(AutomatedJobRequest("A"))
        scheduler.start(a.job_id)
        assert entered.wait(3)
        b = scheduler.add(AutomatedJobRequest("B"))
        c = scheduler.add(AutomatedJobRequest("C"))
        scheduler.start(None)
        scheduler.cancel(b.job_id)
        release.set()
        eventually(lambda: c.status == JobStatus.COMPLETED)
        assert executed == ["A", "C"]
        assert b.status == JobStatus.CANCELLED
        with pytest.raises(ValueError):
            scheduler.retry(a.job_id)
        retry = scheduler.retry(b.job_id)
        assert retry.job_id != b.job_id
        scheduler.start(retry.job_id)
        eventually(lambda: retry.status == JobStatus.COMPLETED)
        assert executed == ["A", "C", "B"]
    finally:
        release.set()
        scheduler.shutdown()


def test_job_failed_never_leaks_raw_technical_exception_text(tmp_path):
    """Users must never see subprocess/OS internals as the failure reason;
    only known, already-written-for-users error types pass through as-is."""
    def run(request):
        if request.folder == "raw-crash":
            raise subprocess.CalledProcessError(1, ["ffmpeg", "-i", "x"])
        raise ValueError("Image file does not exist")

    scheduler = Scheduler(run, lambda *a, **k: None, tmp_path / "queue.json")
    try:
        raw = scheduler.add(AutomatedJobRequest("raw-crash"))
        scheduler.start(raw.job_id)
        eventually(lambda: raw.status == JobStatus.FAILED)
        assert "returned non-zero exit status" not in raw.error
        assert raw.error == "No se pudo completar el video. Revisa el registro tecnico (engine.log) para mas detalles."

        known = scheduler.add(AutomatedJobRequest("known-error"))
        scheduler.start(known.job_id)
        eventually(lambda: known.status == JobStatus.FAILED)
        assert known.error == "Image file does not exist"
    finally:
        scheduler.shutdown()


def test_cancel_running_and_shutdown_cooperative_worker(tmp_path):
    entered = threading.Event()

    def run(request):
        entered.set()
        while True:
            checkpoint()
            time.sleep(0.01)

    scheduler = Scheduler(run, lambda *a, **k: None, tmp_path / "queue.json")
    job = scheduler.add(AutomatedJobRequest("A"))
    scheduler.start(job.job_id)
    assert entered.wait(3)
    scheduler.shutdown()
    assert not scheduler.worker.is_alive()
    assert job.status == JobStatus.CANCELLED


def test_restore_interrupted_job_requires_explicit_retry(tmp_path):
    path = tmp_path / "queue.json"
    job = Job("interrupted", AutomatedJobRequest("A"), JobStatus.RUNNING)
    path.write_text(json.dumps([job.snapshot()]), encoding="utf-8")
    called = []
    scheduler = Scheduler(lambda request: called.append(request) or [], lambda *a, **k: None, path)
    try:
        assert scheduler.snapshots()[0]["status"] == "failed"
        assert not called
        with pytest.raises(ValueError):
            scheduler.start("interrupted")
        retry = scheduler.retry("interrupted")
        scheduler.start(retry.job_id)
        eventually(lambda: retry.status == JobStatus.COMPLETED)
    finally:
        scheduler.shutdown()


def test_emit_failure_on_job_completed_does_not_kill_worker(tmp_path):
    """Regression for audit cluster 4: previously, any exception from `emit()` while
    handling a job_completed transition was caught by _loop's own except-clause, which
    then tried an illegal COMPLETED -> FAILED transition and raised uncaught, killing
    the single render worker thread for the rest of the process lifetime."""
    def flaky_emit(message_type, **kwargs):
        if message_type == "job_completed":
            raise TypeError("payload contains a non-serializable value")

    scheduler = Scheduler(lambda request: [request.folder + ".mp4"], flaky_emit, tmp_path / "queue.json")
    try:
        a = scheduler.add(AutomatedJobRequest("A"))
        scheduler.start(a.job_id)
        eventually(lambda: a.status == JobStatus.COMPLETED)
        assert scheduler.worker.is_alive()

        b = scheduler.add(AutomatedJobRequest("B"))
        scheduler.start(b.job_id)
        eventually(lambda: b.status == JobStatus.COMPLETED)
    finally:
        scheduler.shutdown()


def test_emit_failure_on_job_started_does_not_kill_worker(tmp_path):
    """job_started's emit ran outside any try/except in the original code -- an
    exception there killed the worker before a single job ever ran."""
    def flaky_emit(message_type, **kwargs):
        if message_type == "job_started":
            raise RuntimeError("desktop pipe hiccup")

    scheduler = Scheduler(lambda request: [request.folder + ".mp4"], flaky_emit, tmp_path / "queue.json")
    try:
        a = scheduler.add(AutomatedJobRequest("A"))
        scheduler.start(a.job_id)
        eventually(lambda: a.status == JobStatus.COMPLETED)
        assert scheduler.worker.is_alive()
    finally:
        scheduler.shutdown()


def test_emit_failure_on_job_failed_does_not_corrupt_state(tmp_path):
    def flaky_emit(message_type, **kwargs):
        if message_type == "job_failed":
            raise TypeError("bad payload")

    def run(request):
        raise ValueError("boom")

    scheduler = Scheduler(run, flaky_emit, tmp_path / "queue.json")
    try:
        a = scheduler.add(AutomatedJobRequest("A"))
        scheduler.start(a.job_id)
        eventually(lambda: a.status == JobStatus.FAILED)
        assert scheduler.worker.is_alive()

        b = scheduler.add(AutomatedJobRequest("B"))
        scheduler.start(b.job_id)
        eventually(lambda: b.status == JobStatus.FAILED)
    finally:
        scheduler.shutdown()


def test_finish_queue_drains_but_rejects_new_jobs(tmp_path):
    executed = []
    scheduler = Scheduler(lambda request: executed.append(request.folder) or [], lambda *a, **k: None, tmp_path / "queue.json")
    try:
        first = scheduler.add(AutomatedJobRequest("A"))
        with pytest.raises(ValueError, match="already"):
            scheduler.add(AutomatedJobRequest("A"))
        scheduler.finish_queue()
        with pytest.raises(ValueError, match="closed"):
            scheduler.add(AutomatedJobRequest("B"))
        eventually(lambda: first.status == JobStatus.COMPLETED)
        assert executed == ["A"]
    finally:
        scheduler.shutdown()
