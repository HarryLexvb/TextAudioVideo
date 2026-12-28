from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any

from .errors import UserFacingError
from .text_processing import ORIGINAL, TEXT_MODES


class JobStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    CANCELLING = "cancelling"
    CANCELLED = "cancelled"
    COMPLETED = "completed"
    FAILED = "failed"


TRANSITIONS = {
    JobStatus.PENDING: {JobStatus.RUNNING, JobStatus.CANCELLED},
    JobStatus.RUNNING: {JobStatus.CANCELLING, JobStatus.COMPLETED, JobStatus.FAILED},
    JobStatus.CANCELLING: {JobStatus.CANCELLED},
    JobStatus.CANCELLED: set(), JobStatus.COMPLETED: set(), JobStatus.FAILED: set(),
}


@dataclass(frozen=True)
class ManualJobRequest:
    image: str
    text: str = ""
    text_content: str = ""
    audio: str | None = None
    preview: bool = False
    text_mode: str = ORIGINAL
    font: str | None = None
    output_name: str = "output.mp4"


@dataclass(frozen=True)
class AutomatedJobRequest:
    folder: str
    text_mode: str = ORIGINAL


Request = ManualJobRequest | AutomatedJobRequest


def parse_request(kind: str, payload: dict[str, Any]) -> Request:
    if kind not in {"manual", "automated"}:
        raise ValueError("Unknown job type")
    cls = ManualJobRequest if kind == "manual" else AutomatedJobRequest
    try:
        request = cls(**payload)
    except TypeError as exc:
        raise ValueError("Invalid job fields") from exc
    for name, value in asdict(request).items():
        if name == "preview":
            if type(value) is not bool:
                raise ValueError(f"{name} must be boolean")
        elif name == "text_mode":
            if value not in TEXT_MODES:
                raise ValueError(f"text_mode must be one of {sorted(TEXT_MODES)}")
        elif value is None and name not in {"audio", "font"}:
            raise ValueError(f"{name} must be text")
        elif value is not None and not isinstance(value, str):
            raise ValueError(f"{name} must be text")
    if isinstance(request, ManualJobRequest):
        if not request.image or not (request.text or request.text_content.strip()):
            raise UserFacingError("Image and text are required", code="MANUAL_IMAGE_AND_TEXT_REQUIRED")
    elif not request.folder.strip():
        raise ValueError("Folder is required")
    return request


@dataclass
class Job:
    job_id: str
    request: Request
    status: JobStatus = JobStatus.PENDING
    progress: float = 0.0
    stage: str = "pending"
    error: str | None = None
    outputs: list[str] = field(default_factory=list)
    queued: bool = False

    def transition(self, target: JobStatus) -> None:
        if target not in TRANSITIONS[self.status]:
            raise ValueError(f"Invalid job transition: {self.status.value} -> {target.value}")
        self.status = target

    def snapshot(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id, "status": self.status.value,
            "progress": self.progress, "stage": self.stage, "error": self.error,
            "outputs": list(self.outputs), "queued": self.queued,
            "kind": "manual" if isinstance(self.request, ManualJobRequest) else "automated",
            "folder": self.request.image if isinstance(self.request, ManualJobRequest) else self.request.folder,
            "request": asdict(self.request),
        }
