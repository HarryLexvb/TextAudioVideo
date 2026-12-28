"""Per-job cancellation and diagnostics; scoped to the scheduler thread."""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from threading import Event
from collections.abc import Callable, Iterator


class JobCancelled(RuntimeError):
    """Cancellation won the race with completion."""


@dataclass
class Execution:
    job_id: str
    cancelled: Event = field(default_factory=Event)
    progress: Callable[[float, str], None] = lambda value, stage: None
    completed_outputs: list[str] = field(default_factory=list)

    def check(self) -> None:
        if self.cancelled.is_set():
            raise JobCancelled("processing cancelled")


current_execution: ContextVar[Execution | None] = ContextVar("execution", default=None)


def checkpoint() -> None:
    execution = current_execution.get()
    if execution:
        execution.check()


@contextmanager
def execution_scope(execution: Execution) -> Iterator[None]:
    token = current_execution.set(execution)
    try:
        execution.check()
        yield
    finally:
        current_execution.reset(token)
