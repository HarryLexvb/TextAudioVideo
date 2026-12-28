"""JSONL control plane; all processing is owned by application services."""
from __future__ import annotations

import json
import logging
from logging.handlers import RotatingFileHandler
import os
import sys
import threading
from pathlib import Path

from text_audio_video.application.automated import AutomatedModeError
from text_audio_video.application.scheduler import Scheduler
from text_audio_video.domain.execution import current_execution
from text_audio_video.application.workflows import Workflows
from text_audio_video.config import BASE_DIR, _bundled_binary
from text_audio_video.domain.errors import UserFacingError
from text_audio_video.domain.jobs import parse_request
from text_audio_video.infrastructure.api import ApiClient
from text_audio_video.infrastructure.ffmpeg import FFmpegRunner
from text_audio_video.infrastructure.ffmpeg.runner import contain_engine_process_tree
from text_audio_video.infrastructure.ffmpeg.tools import MediaTools
from text_audio_video.infrastructure.settings import SettingsStore
from text_audio_video.media.video import VideoPipeline
from text_audio_video.domain.redaction import redact
from text_audio_video.infrastructure.diagnostics import SafeFormatter
from text_audio_video.version import APP_VERSION
from .protocol import Envelope, ProtocolError, PROTOCOL_VERSION

CAPABILITIES = ["create_job", "create_manual_job", "start_job", "start_queue",
                "cancel_job", "retry_job", "get_state_snapshot", "get_settings",
                "set_settings", "finish_queue", "shutdown"]
logger = logging.getLogger("text_audio_video.engine")


class CorrelationFilter(logging.Filter):
    def filter(self, record):
        execution = current_execution.get()
        record.job_id = getattr(record, "job_id", execution.job_id if execution else "-")
        record.request_id = getattr(record, "request_id", "-")
        return True


class EventSink:
    def __init__(self, stream=None):
        self.stream = stream or sys.stdout
        self.lock = threading.Lock()
        self.disconnected = threading.Event()

    def emit(self, message_type, *, request_id=None, job_id=None, **payload):
        message = Envelope(message_type, request_id=request_id, job_id=job_id, payload=payload)
        try:
            line = json.dumps(message.to_dict(), ensure_ascii=False) + "\n"
        except TypeError:
            # A non-serializable payload value is this one message's problem, not the
            # pipe's -- the desktop connection is still alive. Drop the message and keep
            # going instead of tearing down the whole event stream (or the caller's state
            # machine, for callers that treat emit() failures as fatal -- see Scheduler._emit).
            logger.exception("event payload not JSON-serializable message_type=%s", message_type)
            return
        with self.lock:
            try:
                self.stream.write(line)
                self.stream.flush()
            except (OSError, ValueError):
                self.disconnected.set()


class EngineServer:
    def __init__(self, *, state_root=None, api=None, event_stream=None):
        # Windows redirected streams may default to a legacy code page. JSONL
        # is always UTF-8, independently of the host console/locale.
        event_stream = event_stream or sys.stdout
        for stream in (sys.stdin, event_stream):
            if hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8", errors="strict")
        if hasattr(sys.stderr, "reconfigure"):
            sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
        self.engine_job_handle = contain_engine_process_tree()
        self.events = EventSink(event_stream)
        root = state_root or Path(os.environ.get("TAV_STATE_DIRECTORY",
                    str(Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Synavelo")))
        self.settings = SettingsStore(root)
        root.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(root / "engine.log", maxBytes=4*1024*1024, backupCount=3, encoding="utf-8")
        handler.addFilter(CorrelationFilter())
        handler.setFormatter(SafeFormatter("%(asctime)s %(levelname)s process=engine job_id=%(job_id)s request_id=%(request_id)s %(name)s %(message)s"))
        logging.getLogger().addHandler(handler)
        logging.getLogger().setLevel(logging.INFO)
        self.ffmpeg = FFmpegRunner(_bundled_binary("ffmpeg"))
        self.ffprobe = FFmpegRunner(_bundled_binary("ffprobe"))
        self.pipeline = VideoPipeline(MediaTools(self.ffmpeg, self.ffprobe, api or ApiClient()))
        self.workflows = Workflows(self.pipeline, self.settings)
        self.scheduler = Scheduler(self.workflows.run, self.events.emit, root / "queue-state.json")
        self.stopping = False

    def ready(self, request_id=None):
        self.events.emit("ready", request_id=request_id, capabilities=CAPABILITIES,
                         app_version=APP_VERSION, engine_version=APP_VERSION)

    def start(self):
        self.events.emit("hello", engine_protocol=PROTOCOL_VERSION, pid=os.getpid(), engine_version=APP_VERSION)
        self.ready()
        try:
            while not self.stopping and not self.events.disconnected.is_set():
                line = sys.stdin.readline(65537)
                if not line:
                    break
                # Some Windows clients (notably naive StreamWriter-based stdin
                # writers) emit a stray UTF-8 BOM on the first line due to a
                # well-known .NET Process.StandardInput.BaseStream quirk.
                # Stripping U+FEFF is always safe: it is never valid JSON content.
                line = line.lstrip(chr(0xFEFF))
                message = None
                try:
                    if len(line) > 65536:
                        # Drain this single invalid frame, not subsequent valid commands.
                        while line and not line.endswith("\n"):
                            line = sys.stdin.readline(65537)
                        raise ProtocolError("Message exceeds 64 KiB")
                    message = Envelope.from_dict(json.loads(line))
                    self.handle(message)
                except (ValueError, KeyError, TypeError, OSError, AutomatedModeError) as error:
                    # AutomatedModeError is a plain Exception (not ValueError), used for folder
                    # discovery/validation failures raised synchronously from handle() during
                    # create_job -- without this, an invalid Automated folder crashed the whole
                    # Engine process instead of returning a graceful backend_error (pre-existing
                    # bug, found while auditing user-facing error delivery).
                    code = getattr(error, "code", None) or type(error).__name__
                    params = getattr(error, "params", None) or {}
                    self.events.emit("backend_error", request_id=message.request_id if message else None,
                                     code=code, params=params, detail=redact(str(error)))
        finally:
            self.shutdown()

    def handle(self, message):
        kind, payload, identifier = message.message_type, message.payload or {}, message.job_id
        logger.info("command received message_type=%s", kind,
                    extra={"request_id": message.request_id or "-", "job_id": identifier or "-"})
        if self.stopping:
            raise UserFacingError("Engine is shutting down", code="ENGINE_SHUTTING_DOWN")
        if kind in {"create_job", "create_manual_job"}:
            request = parse_request("manual" if kind == "create_manual_job" else "automated", payload)
            self.workflows.validate(request)
            job = self.scheduler.add(request, identifier)
            self.events.emit("ack", request_id=message.request_id, job_id=job.job_id, action=kind)
            if kind == "create_job" and self.scheduler.queue_enabled:
                self.scheduler.start(job.job_id)
        elif kind in {"start_job", "start_queue"}:
            if kind == "start_job" and not identifier:
                raise ValueError("job_id required")
            self.scheduler.start(identifier if kind == "start_job" else None)
            self.events.emit("ack", request_id=message.request_id, job_id=identifier, action=kind)
        elif kind == "cancel_job":
            if not identifier:
                raise ValueError("job_id required")
            self.scheduler.cancel(identifier)
            self.events.emit("ack", request_id=message.request_id, job_id=identifier, action=kind)
        elif kind == "retry_job":
            job = self.scheduler.retry(identifier)
            self.events.emit("ack", request_id=message.request_id, job_id=job.job_id, action=kind)
        elif kind == "get_state_snapshot":
            self.events.emit("state_snapshot", request_id=message.request_id, jobs=self.scheduler.snapshots(), accepting_jobs=self.scheduler.accepting)
        elif kind == "finish_queue":
            self.scheduler.finish_queue()
            self.events.emit("ack", request_id=message.request_id, action=kind)
        elif kind == "get_settings":
            self.events.emit("settings_updated", request_id=message.request_id, **self.settings.snapshot())
        elif kind == "set_settings":
            if self.scheduler.current:
                raise UserFacingError("Wait until the active job finishes before changing engine settings",
                                      code="SETTINGS_LOCKED_DURING_JOB")
            self.events.emit("settings_updated", request_id=message.request_id, **self.settings.update(payload))
        elif kind == "hello":
            self.ready(message.request_id)
        elif kind == "shutdown":
            self.stopping = True
            self.events.emit("ack", request_id=message.request_id, action="shutdown")
        else:
            raise ProtocolError("Expected a supported command")

    def shutdown(self):
        self.stopping = True
        try:
            self.scheduler.shutdown()
        finally:
            self.ffmpeg.terminate_all()
            self.ffprobe.terminate_all()


def main():
    if not getattr(sys, "frozen", False):
        from dotenv import load_dotenv
        load_dotenv(BASE_DIR / ".env")
    protocol_stream = sys.stdout
    sys.stdout = sys.stderr
    server = EngineServer(event_stream=protocol_stream)
    # Uncaught errors must go through the safe log, not to stderr with their messages.
    sys.excepthook = lambda kind, value, trace: logger.critical(
        "unhandled error", exc_info=(kind, value, trace))
    threading.excepthook = lambda args: logger.critical(
        "unhandled thread error", exc_info=(args.exc_type, args.exc_value, args.exc_traceback))
    server.start()


if __name__ == "__main__":
    main()
