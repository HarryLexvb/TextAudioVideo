"""Privacy-safe log formatting and the bridge for progress messages (never writes IPC stdout)."""
import logging
import traceback
from pathlib import PurePath

from ..domain.redaction import describe_error, redact


class SafeFormatter(logging.Formatter):
    """Formats records without exception messages or absolute paths."""

    def formatException(self, ei) -> str:
        error, lines = ei[1], []
        while error is not None:
            lines.append(describe_error(error))
            lines += [
                f"  at {PurePath(frame.filename).name}:{frame.lineno} in {frame.name}"
                for frame in traceback.extract_tb(error.__traceback__)
            ]
            error = error.__cause__ or (None if error.__suppress_context__ else error.__context__)
        return "\n".join(lines)

    def format(self, record: logging.LogRecord) -> str:
        # Another handler may have cached an unfiltered traceback on the record.
        record.exc_text = None
        text = redact(super().format(record))
        record.exc_text = None
        return text


def report(*values, sep=" ", end="\n", flush=False):
    message = sep.join(str(v) for v in values).strip()
    if message:
        logging.getLogger("text_audio_video.media").info(message)
