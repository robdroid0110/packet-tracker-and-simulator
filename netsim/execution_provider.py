"""Shared in-memory lifecycle for opt-in, bounded execution providers.

This module owns job admission, identity, cancellation and terminal state.
Providers remain responsible for their actual isolation and resource limits.
No arbitrary command or external guest is accepted here.
"""
from contextlib import contextmanager
from dataclasses import dataclass, field
from threading import Condition, Event
from time import monotonic
from uuid import uuid4
import re

from .model import LabError


class RuntimeUnavailable(LabError):
    pass


class RuntimeBusy(LabError):
    pass


class RuntimeCancelled(RuntimeUnavailable):
    pass


class RuntimeConflict(LabError):
    pass


@dataclass
class Job:
    id: str
    started: float
    cancel_event: Event = field(default_factory=Event)
    phase: str = "checking"

    def check(self):
        if self.cancel_event.is_set():
            raise RuntimeCancelled("The execution job was cancelled.")


class ProviderLifecycle:
    """One concurrent job; only the current identity can be cancelled.

    A slot is not released until the provider returns from cleanup. Terminal
    metadata is bounded to the most recent job, with no lab data or outputs.
    """
    def __init__(self, provider):
        self.provider = provider
        self._condition = Condition()
        self._active = None
        self._last = None
        self._closed = False

    def describe(self):
        with self._condition:
            job = self._active
            return {"version": 1, "provider": self.provider, "closed": self._closed,
                    "active": None if job is None else {
                        "id": job.id, "phase": "cancelling" if job.cancel_event.is_set() else job.phase,
                        "elapsed_ms": round((monotonic() - job.started) * 1000, 2)},
                    "last": None if self._last is None else dict(self._last)}

    @contextmanager
    def acquire(self):
        with self._condition:
            if self._closed:
                raise RuntimeUnavailable("The execution provider is closed.")
            if self._active is not None:
                raise RuntimeBusy("An execution job is already running.")
            job = Job(uuid4().hex, monotonic())
            self._active = job
        outcome = "failed"
        try:
            yield job
            with self._condition:
                job.check()
                outcome = "completed"
        except RuntimeCancelled:
            outcome = "cancelled"
            raise
        finally:
            with self._condition:
                # The terminal transition and slot release are atomic with
                # cancellation; do not publish a result after accepted cancel.
                cancelled = job.cancel_event.is_set()
                self._last = {"id": job.id, "outcome": "cancelled" if cancelled else outcome,
                              "elapsed_ms": round((monotonic() - job.started) * 1000, 2)}
                self._active = None
                self._condition.notify_all()
            if cancelled and outcome != "cancelled":
                raise RuntimeCancelled("The execution job was cancelled.")

    def running(self, job):
        with self._condition:
            if self._active is not job:
                raise RuntimeConflict("Execution job is no longer active.")
            job.check()
            job.phase = "running"

    def cancel(self, job_id):
        if not isinstance(job_id, str) or not re.fullmatch(r"[0-9a-f]{32}", job_id):
            raise LabError("A current execution job ID is required.")
        with self._condition:
            job = self._active
            if job is None or job.id != job_id:
                raise RuntimeConflict("Execution job is no longer active.")
            job.cancel_event.set()
            return {"ok": True, "id": job.id, "phase": "cancelling"}

    def close(self, timeout=3):
        """Reject new jobs, cancel current ownership and wait for cleanup."""
        with self._condition:
            self._closed = True
            if self._active is not None:
                self._active.cancel_event.set()
            return self._condition.wait_for(lambda: self._active is None, timeout=timeout)
