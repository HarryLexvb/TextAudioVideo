"""Removes private path fragments from text that is logged or serialized as an error."""
import re
from pathlib import Path

# Drive, UNC, file URL or POSIX absolute path. Paths may contain spaces and quotes, so
# everything from the first match to the end of the line is dropped.
_PATH_START = re.compile(
    r"""(?<![A-Za-z0-9])(?:file:/{2,}|[A-Za-z]:[\\/]|\\\\(?=[^\\\s])|/(?=[^/\s"'<>]+/))"""
)
# Fixed phrases that are safe to keep because they say what went wrong.
_REASONS = (
    "No such file or directory",
    "Permission denied",
    "Invalid data found when processing input",
    "No space left on device",
    "Unknown encoder",
)


def redact(text: str) -> str:
    lines = []
    for line in text.split("\n"):
        match = _PATH_START.search(line)
        if match:
            reason = next((r for r in _REASONS if line.rstrip().endswith(f": {r}")), None)
            line = line[: match.start()] + "<path>" + (f": {reason}" if reason else "")
        user = Path.home().name
        if len(user) >= 3:
            line = re.sub(rf"(?<!\w){re.escape(user)}(?!\w)", "<user>", line, flags=re.IGNORECASE)
        lines.append(line)
    return "\n".join(lines)


def describe_error(error: BaseException) -> str:
    """Exception type plus a known category; never the message itself."""
    message = str(error)
    reason = next((r for r in _REASONS if r in message), None)
    code = getattr(error, "code", None)
    parts = [type(error).__name__]
    if isinstance(code, str):
        parts.append(f"code={code}")
    if reason:
        parts.append(f"reason={reason!r}")
    return " ".join(parts)
