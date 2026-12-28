import threading
import time
from unittest.mock import Mock

import pytest

from text_audio_video.domain.execution import Execution, JobCancelled, execution_scope
from text_audio_video.infrastructure.api import ApiClient, ApiError


def _api_thread_count() -> int:
    return sum(1 for t in threading.enumerate() if t.name == "api-request")


def _spawn_orphan(client: ApiClient, release: threading.Event, job_id: str):
    """Drives one `_wait()` call to completion of its *admission* phase and then cancels
    it once the spawned `work()` thread is confirmed alive -- exactly the production
    sequence: the scheduler-worker thread unwinds via `JobCancelled` while the daemon
    `work()` thread it left behind keeps running/blocking on `release` (standing in for a
    slow/stuck HTTP call), i.e. an orphan. Returns once the cancellation has been observed.

    Note: cancellation timing is keyed off the live "api-request" thread count, not off the
    operation itself starting -- `_gate` serializes actual `operation()` execution, so a 2nd
    (or later) concurrently-admitted orphan's thread may sit blocked on `_gate.acquire()`
    without ever reaching `operation()` while an earlier orphan still holds the gate. It is
    still a real, live, slot-holding thread, which is exactly the condition under test."""

    def operation():
        assert release.wait(30), "test setup failure: orphan never released"
        return {"ok": True}

    execution = Execution(job_id)
    before = _api_thread_count()

    def canceller():
        deadline = time.monotonic() + 3
        while _api_thread_count() <= before and time.monotonic() < deadline:
            time.sleep(0.01)
        execution.cancelled.set()

    threading.Thread(target=canceller, daemon=True).start()
    with execution_scope(execution), pytest.raises(JobCancelled):
        client._wait(operation)


def test_gate_wedge_bounded_by_timeout_not_infinite():
    """Regression for Cluster 7 (ApiClient orphan request threads): before this fix,
    `_gate` was a plain, timeout-less Lock. If a peer defeats requests' read-timeout by
    trickling bytes slowly (never letting a single recv() stall long enough to trip it),
    `operation()` can run far longer than any nominal timeout while holding `_gate` for its
    entire duration. Every subsequent call — for any later, unrelated job — would then block
    on `_gate.acquire()` forever, permanently wedging the single process-lifetime ApiClient.

    This asserts a second, concurrent caller now fails fast (bounded by `_GATE_TIMEOUT`)
    instead of hanging, once the first caller has wedged the gate.
    """
    client = ApiClient()
    client._GATE_TIMEOUT = 0.3  # keep the test fast; production default is a generous safety net

    stuck_entered = threading.Event()
    release_stuck = threading.Event()

    def stuck_operation():
        stuck_entered.set()
        assert release_stuck.wait(5), "test setup failure: never released the stuck operation"
        return {"ok": True}

    stuck_thread = threading.Thread(target=lambda: client._wait(stuck_operation), daemon=True)
    stuck_thread.start()
    try:
        assert stuck_entered.wait(2), "stuck operation never started"

        start = time.monotonic()
        with pytest.raises(ApiError):
            client._wait(lambda: {"ok": True})
        elapsed = time.monotonic() - start
        assert elapsed < 2.0, (
            f"second caller should fail fast once the gate-acquire times out, took {elapsed}s"
        )
    finally:
        release_stuck.set()
    assert stuck_thread.join(3) is None
    assert not stuck_thread.is_alive()


def test_gate_timeout_default_is_generous_enough_for_real_calls():
    """The bound exists only to recover from a wedged gate, not to interrupt legitimate
    slow-but-finite calls (e.g. large Whisper uploads). It must stay comfortably above the
    client's own connect+read timeout."""
    client = ApiClient()
    assert client._GATE_TIMEOUT >= sum(client.timeout) * 4


def test_normal_sequential_calls_still_succeed_after_gate_fix():
    """Normal (non-wedged) behavior must be unaffected: two independent, quick calls in a
    row both succeed, and neither observes the gate as contended."""
    client = ApiClient()
    client.session.post = lambda *a, **k: _ok_response()

    first = client.request("https://fixture.invalid")
    second = client.request("https://fixture.invalid")
    assert first == {"ok": True}
    assert second == {"ok": True}


def _ok_response():
    response = Mock(status_code=200)
    response.json.return_value = {"ok": True}
    return response


def test_ordinary_non_cancelled_request_completes_and_leaves_no_thread_behind():
    """Normal-behavior baseline: a plain, non-cancelled call completes and its
    `work()` thread exits cleanly afterwards -- no lingering "api-request" thread, no
    held slot/gate left over."""
    baseline = _api_thread_count()
    client = ApiClient()
    execution = Execution("normal-job")
    with execution_scope(execution):
        result = client._wait(lambda: {"ok": True})
    assert result == {"ok": True}
    deadline = time.monotonic() + 2
    while _api_thread_count() != baseline and time.monotonic() < deadline:
        time.sleep(0.02)
    assert _api_thread_count() == baseline


def test_orphans_from_repeated_cancellations_never_exceed_the_slot_bound():
    """Cluster 7, item (a)/(b): repeatedly cancelling in-flight requests must not let
    orphaned `work()` threads accumulate without bound. `_slots` (BoundedSemaphore(2))
    structurally caps concurrently-alive "api-request" threads at 2 regardless of how
    many cancel-then-retry cycles have happened -- a 3rd+ attempt while both permits are
    held must be cancellable in the admission loop *without* ever spawning a thread."""
    baseline = _api_thread_count()
    client = ApiClient()
    release = threading.Event()

    # Two cancelled-but-still-running orphans pin both semaphore permits.
    for i in range(2):
        _spawn_orphan(client, release, f"orphan-{i}")
    assert _api_thread_count() - baseline == 2

    # Four more cancel cycles arrive while both slots are already pinned. Each one must
    # be cancelled inside `_wait`'s admission loop (line "while not self._slots.acquire(...)")
    # and must not create a 3rd/4th/... "api-request" thread.
    for k in range(4):
        execution = Execution(f"queued-{k}")
        with execution_scope(execution):
            execution.cancelled.set()
            with pytest.raises(JobCancelled):
                client._wait(lambda: {"ok": True})
        assert _api_thread_count() - baseline == 2, (
            "orphan count grew past the semaphore's bound of 2 -- this would be a real "
            "unbounded resource leak, not the accepted bounded behavior"
        )

    release.set()
    deadline = time.monotonic() + 3
    while _api_thread_count() != baseline and time.monotonic() < deadline:
        time.sleep(0.02)
    assert _api_thread_count() == baseline, "orphan threads must exit once their operation returns"


def test_pending_caller_proceeds_once_orphans_release_not_starved_forever():
    """Cluster 7, item (b): both semaphore slots can be pinned by cancelled-but-still-
    running orphans, but this self-limits at 2 and never grows. A brand-new, legitimate
    caller queued behind two such orphans is delayed until a slot frees -- it is not
    starved forever (no deadlock), proving the bound is a real ceiling, not a false one."""
    baseline = _api_thread_count()
    client = ApiClient()
    release_orphans = threading.Event()
    for i in range(2):
        _spawn_orphan(client, release_orphans, f"pending-orphan-{i}")
    assert _api_thread_count() - baseline == 2

    pending_result = {}

    def pending_call():
        pending_result["value"] = client._wait(lambda: {"pending": True})

    pending_thread = threading.Thread(target=pending_call, daemon=True)
    pending_thread.start()
    time.sleep(0.3)
    assert pending_thread.is_alive(), "expected the 3rd caller to still be waiting for a free slot"

    release_orphans.set()
    assert pending_thread.join(5) is None
    assert not pending_thread.is_alive(), "pending caller must proceed once a slot frees, not hang forever"
    assert pending_result["value"] == {"pending": True}

    deadline = time.monotonic() + 3
    while _api_thread_count() != baseline and time.monotonic() < deadline:
        time.sleep(0.02)
    assert _api_thread_count() == baseline


def test_orphan_thread_is_daemon_and_shared_session_untouched_on_shutdown():
    """Cluster 7, item (c): nothing in ApiClient ever closes the shared `requests.Session`
    out from under an in-flight orphan, and an orphaned `work()` thread is always a daemon
    thread, so it can never block interpreter/process shutdown. A second, independent
    ApiClient (e.g. representing an engine restart) is completely unaffected by another
    instance's still-running orphan -- there is no shared global lock/session."""
    baseline = _api_thread_count()
    client = ApiClient()
    client.session.close = Mock(side_effect=AssertionError("nothing should close the shared session"))

    release = threading.Event()
    _spawn_orphan(client, release, "shutdown-orphan")

    orphan_threads = [t for t in threading.enumerate() if t.name == "api-request"]
    assert len(orphan_threads) - baseline == 1
    orphan = orphan_threads[-1]
    assert orphan.daemon, "an orphaned api-request thread must be a daemon so it cannot block shutdown"

    # A fresh, independent ApiClient behaves normally while the old orphan is still alive.
    fresh = ApiClient()
    fresh.session.post = lambda *a, **k: _ok_response()
    assert fresh.request("https://fixture.invalid") == {"ok": True}

    assert not client.session.close.called

    release.set()
    orphan.join(5)
    assert not orphan.is_alive()
