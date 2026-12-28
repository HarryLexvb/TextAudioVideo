"""Single render worker, typed job state, durable metadata, one source of truth."""
from __future__ import annotations

import json
import os
import logging
import tempfile
import threading
import time
import uuid
from functools import partial
from collections import deque
from pathlib import Path
from typing import Callable, Any

from ..domain.errors import UserFacingError
from ..domain.redaction import redact
from ..domain.jobs import AutomatedJobRequest, Job, JobStatus, Request, parse_request
from ..infrastructure.api import ApiError
from ..infrastructure.filesystem import temp_root
from ..infrastructure.fonts import FontUnavailableError
from ..infrastructure.settings import atomic_json
from .automated import AutomatedModeError
from ..domain.execution import Execution, JobCancelled, execution_scope

logger = logging.getLogger(__name__)

# Messages already written for end users (validation, font, API, folder
# errors) pass through as-is. Anything else -- subprocess exit codes, OS
# errors, unexpected exceptions -- must never reach the user as raw text;
# the full technical detail is always preserved via logger.exception.
_USER_FACING_ERRORS = (ValueError, ApiError, FontUnavailableError, AutomatedModeError)
_GENERIC_FAILURE_MESSAGE = "No se pudo completar el video. Revisa el registro tecnico (engine.log) para mas detalles."
_GENERIC_FAILURE_CODE = "RENDER_FAILED_GENERIC"


def _user_facing_error(error: Exception) -> tuple[str | None, dict, str]:
    """Returns (code, params, detail). `code`/`params` are None/empty for exceptions that
    were never opted into the code+params classification (see domain.errors.UserFacingError)
    -- WPF falls back to showing `detail` verbatim for those, exactly as before this existed."""
    if isinstance(error, _USER_FACING_ERRORS):
        return getattr(error, "code", None), getattr(error, "params", None) or {}, redact(str(error))
    return _GENERIC_FAILURE_CODE, {}, _GENERIC_FAILURE_MESSAGE


class Scheduler:
    def __init__(self, run: Callable, emit: Callable, state_file: Path):
        self.run = run
        self.emit = emit
        self.state_file = state_file
        self.condition = threading.Condition(threading.RLock())
        self.jobs: dict[str, Job] = {}
        self.pending: deque[str] = deque()
        self.current: Execution | None = None
        self.stopping = False
        self.queue_enabled = False
        self.accepting = True
        self.session_folders: set[str] = set()
        self.last_progress = 0.0
        if state_file.exists():
            try:
                items = json.loads(state_file.read_text(encoding="utf-8"))
                jobs: dict[str, Job] = {}
                for item in items:
                    job = Job(item["job_id"], parse_request(item["kind"], item["request"]),
                              JobStatus(item["status"]), item["progress"], item["stage"],
                              redact(item["error"]) if item["error"] else item["error"], item["outputs"])
                    if job.status in {JobStatus.RUNNING, JobStatus.CANCELLING}:
                        job.status, job.error = JobStatus.FAILED, "Engine stopped unexpectedly; retry explicitly."
                    jobs[job.job_id] = job
                self.jobs = jobs
            except (json.JSONDecodeError, ValueError, KeyError, TypeError, OSError, UnicodeDecodeError):
                # A corrupted/unreadable queue-state.json must not crash the Engine at
                # startup -- start with an empty queue instead. The file on disk is left
                # untouched (not deleted); it is only overwritten by the next _save().
                logger.exception("queue-state.json is corrupt or unreadable; starting with an empty queue")
        self.worker = threading.Thread(target=self._loop, name="render-scheduler", daemon=True)
        self.worker.start()

    def _emit(self, message_type: str, **kwargs) -> None:
        """Event delivery is best-effort and must never affect job state: a failure to
        notify the UI (e.g. an unexpected exception from the injected `emit`) is not a
        job failure, and must never reach `_loop`'s except-clause, which would otherwise
        attempt an illegal state transition on an already-terminal job and kill the
        single render worker thread permanently."""
        try:
            self.emit(message_type, **kwargs)
        except Exception:
            logger.exception("event emission failed message_type=%s", message_type)

    def snapshots(self) -> list[dict[str, Any]]:
        with self.condition:
            return [job.snapshot() for job in self.jobs.values()]

    def _save(self) -> None:
        atomic_json(self.state_file, self.snapshots())

    def add(self, request: Request, job_id: str | None = None, *, retry: bool = False) -> Job:
        with self.condition:
            if self.stopping or not self.accepting:
                raise UserFacingError("Queue is closed; restart the Engine to begin a new session",
                                      code="QUEUE_CLOSED")
            if isinstance(request, AutomatedJobRequest) and not retry:
                key = os.path.normcase(os.path.abspath(request.folder))
                if key in self.session_folders:
                    raise UserFacingError("Folder is already in the queue; use retry for failed/cancelled jobs",
                                          code="AUTOMATED_FOLDER_ALREADY_QUEUED")
            identifier = job_id or uuid.uuid4().hex
            if identifier in self.jobs:
                raise ValueError("Duplicate job id")
            job = Job(identifier, request)
            self.jobs[identifier] = job
            if isinstance(request, AutomatedJobRequest):
                self.session_folders.add(os.path.normcase(os.path.abspath(request.folder)))
            self._save()
            self._emit("job_added", job_id=identifier, **{k: v for k, v in job.snapshot().items() if k != "job_id"})
            return job

    def start(self, identifier: str | None) -> None:
        with self.condition:
            if self.stopping:
                raise ValueError("Engine is shutting down")
            if identifier is None:
                self.queue_enabled = True
            jobs = [self.jobs[identifier]] if identifier else list(self.jobs.values())
            for job in jobs:
                if identifier and job.status != JobStatus.PENDING:
                    raise ValueError("Only pending jobs can start; use retry for failed jobs")
                if job.status == JobStatus.PENDING and not job.queued:
                    self.pending.append(job.job_id)
                    job.queued = True
            self._save()
            self.condition.notify_all()

    def retry(self, identifier: str) -> Job:
        with self.condition:
            old = self.jobs[identifier]
            if old.status not in {JobStatus.FAILED, JobStatus.CANCELLED}:
                raise ValueError("Retry requires a failed or cancelled job")
            return self.add(old.request, retry=True)

    def finish_queue(self) -> None:
        with self.condition:
            self.accepting = False
            self.start(None)
            self._emit("backend_status", accepting_jobs=False)

    def cancel(self, identifier: str) -> None:
        with self.condition:
            job = self.jobs[identifier]
            if job.status == JobStatus.PENDING:
                job.transition(JobStatus.CANCELLED)
                job.queued = False
                self.pending = deque(k for k in self.pending if k != identifier)
                self._emit("job_cancelled", job_id=identifier)
            elif job.status == JobStatus.RUNNING:
                job.transition(JobStatus.CANCELLING)
                if self.current:
                    self.current.cancelled.set()
                self._emit("job_cancelling", job_id=identifier)
            elif job.status != JobStatus.CANCELLING:
                raise ValueError("Job is already terminal")
            self._save()

    def _progress(self, identifier: str, value: float, stage: str) -> None:
        with self.condition:
            job = self.jobs[identifier]
            if job.status != JobStatus.RUNNING:
                return
            job.progress = min(99.0, max(0.0, value * 100))
            job.stage = stage
            now = time.monotonic()
            if now - self.last_progress >= 0.1:
                self.last_progress = now
                self._emit("progress", job_id=identifier, progress=job.progress, stage=stage)

    def _loop(self) -> None:
        while True:
            with self.condition:
                self.condition.wait_for(lambda: self.pending or self.stopping)
                if self.stopping:
                    return
                identifier = self.pending.popleft()
                job = self.jobs[identifier]
                job.transition(JobStatus.RUNNING)
                job.queued = False
                self.current = Execution(identifier, progress=partial(self._progress, identifier))
                execution = self.current
                self._save()
                self._emit("job_started", job_id=identifier)
            try:
                with tempfile.TemporaryDirectory(prefix="text-audio-video-job-") as directory:
                    token = temp_root.set(Path(directory))
                    try:
                        with execution_scope(execution):
                            outputs = self.run(job.request)
                            execution.check()
                    finally:
                        temp_root.reset(token)
                with self.condition:
                    execution.check()
                    job.outputs = outputs
                    job.transition(JobStatus.COMPLETED)
                    job.progress = 100
                    self._emit("job_completed", job_id=identifier, outputs=outputs,
                               output=outputs[0] if outputs else None)
            except Exception as error:
                with self.condition:
                    job.outputs = list(execution.completed_outputs)
                    if execution.cancelled.is_set() or isinstance(error, JobCancelled):
                        if job.status == JobStatus.RUNNING:
                            job.transition(JobStatus.CANCELLING)
                        job.transition(JobStatus.CANCELLED)
                        self._emit("job_cancelled", job_id=identifier, outputs=job.outputs)
                    else:
                        job.transition(JobStatus.FAILED)
                        code, params, job.error = _user_facing_error(error)
                        logger.exception("job failed job_id=%s", identifier)
                        self._emit("job_failed", job_id=identifier, code=code, params=params,
                                   detail=job.error, outputs=job.outputs)
            finally:
                with self.condition:
                    self.current = None
                    self._save()

    def shutdown(self) -> None:
        with self.condition:
            self.stopping = True
            if self.current and self.jobs[self.current.job_id].status in {JobStatus.RUNNING, JobStatus.CANCELLING}:
                self.cancel(self.current.job_id)
            self.condition.notify_all()
        self.worker.join(timeout=20)
        if self.worker.is_alive():
            raise RuntimeError("Worker did not stop within shutdown deadline")
