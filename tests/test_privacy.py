"""Private path fragments must not reach logs or serialized errors."""
import json
import logging
from pathlib import Path

import pytest
from PIL import Image

from tests.test_engine_e2e import Client
from text_audio_video.domain.redaction import describe_error, redact
from text_audio_video.infrastructure.diagnostics import SafeFormatter

SECRET = "Private Client"


@pytest.mark.parametrize("text", [
    rf"cannot open C:\Users\someone\{SECRET}\a b.mp4: denied",
    rf"cannot open \\server\{SECRET}\a.mp4",
    f"cannot open /home/someone/{SECRET}/a.mp4",
    rf"""  File "C:\Users\O'Brien\{SECRET}\x.py", line 3""",
    "see file:///C:/Private%20Client/a.mp4",
    f"[Errno 2] No such file or directory: 'C:\\\\{SECRET}\\\\a.txt'",
])
def test_redact_removes_path_fragments(text):
    cleaned = redact(text)
    assert "Private" not in cleaned
    assert "<path>" in cleaned


def test_redact_keeps_ordinary_text_and_known_reasons():
    ordinary = "video 1/2 and/or https://example.invalid"
    assert redact(ordinary) == ordinary
    assert redact(r"C:\x\a b.mp4: Permission denied") == "<path>: Permission denied"


def test_log_formatter_never_writes_exception_messages():
    try:
        try:
            raise OSError(f"{SECRET}.mp4: No such file or directory")
        except OSError as cause:
            raise RuntimeError(f"ffmpeg failed for {SECRET}") from cause
    except RuntimeError as error:
        record = logging.LogRecord("x", logging.ERROR, __file__, 1, "job failed", None,
                                   (type(error), error, error.__traceback__))
        record.exc_text = f"cached {SECRET}"
    text = SafeFormatter().format(record)
    assert SECRET not in text
    assert "RuntimeError" in text and "reason='No such file or directory'" in text
    assert "test_privacy.py:" in text and str(Path(__file__).parent) not in text
    assert describe_error(ValueError(SECRET)) == "ValueError"


def test_engine_log_and_error_payloads_hold_no_private_fragments(tmp_path):
    private = tmp_path / "Private Client"
    private.mkdir()
    (private / "text.txt").write_text("Texto de prueba.", encoding="utf-8")
    (private / "Private-broken.png").write_bytes(b"not an image")
    Image.new("RGB", (90, 160), (40, 60, 140)).save(private / "valid.png")
    client = Client(tmp_path)
    try:
        client.send("create_job", "missing", folder=str(private / "nope"), text_mode="original")
        client.wait("backend_error")
        client.send("create_manual_job", "manual", image=str(private / "nope.png"),
                    text=str(private / "nope.txt"), text_content="", output_name="o.mp4")
        client.send("create_job", "partial", folder=str(private), text_mode="original")
        client.wait("job_added", "partial")
        client.send("start_job", "partial")
        client.wait("job_failed", "partial", timeout=120)
    finally:
        client.close()
    errors = [
        json.dumps([m["payload"].get(key) for key in ("detail", "params", "error")])
        for m in client.history
        if m["message_type"] in {"backend_error", "job_failed"}
    ]
    queued = json.loads((tmp_path / "state" / "queue-state.json").read_text(encoding="utf-8"))
    errors += [json.dumps(job["error"]) for job in queued]
    log = (tmp_path / "state" / "engine.log").read_text(encoding="utf-8")
    for text in [log, "".join(client.errors), *errors]:
        assert "Private" not in text and str(tmp_path) not in text
    assert len(errors) >= 3 and "job failed job_id=partial" in log
