"""EventSink.emit must isolate a single bad payload from the desktop connection.

Regression coverage for audit cluster 4: a non-JSON-serializable value in an emitted
payload (e.g. a stray Path/exception object) is this one message's problem, not proof
the stdout pipe to the desktop is broken -- it must be logged and dropped, not treated
the same as a real OSError/ValueError writing to a closed stream.
"""
import io
import json

from engine.server import EventSink


def test_non_serializable_payload_is_dropped_without_disconnecting():
    stream = io.StringIO()
    sink = EventSink(stream)

    class Unserializable:
        pass

    sink.emit("job_completed", job_id="j1", outputs=[Unserializable()])

    assert not sink.disconnected.is_set()
    assert stream.getvalue() == ""


def test_normal_payload_still_written_after_a_bad_one():
    stream = io.StringIO()
    sink = EventSink(stream)

    class Unserializable:
        pass

    sink.emit("job_completed", job_id="j1", outputs=[Unserializable()])
    sink.emit("progress", job_id="j2", progress=42.0, stage="rendering")

    assert not sink.disconnected.is_set()
    lines = [line for line in stream.getvalue().splitlines() if line]
    assert len(lines) == 1
    decoded = json.loads(lines[0])
    assert decoded["message_type"] == "progress"
    assert decoded["payload"]["progress"] == 42.0


def test_real_write_failure_still_marks_disconnected():
    class BrokenStream:
        def write(self, _data):
            raise OSError("pipe closed")

        def flush(self):
            pass

    sink = EventSink(BrokenStream())
    sink.emit("progress", job_id="j1", progress=1.0, stage="x")

    assert sink.disconnected.is_set()
