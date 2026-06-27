"""In-memory registry of async research jobs (polled via /api/research/status).

Not persisted (the synthesis result is persisted separately via ResearchStore).
Single-worker only.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from models.schemas import JobStatus, JobStep, ResearchResult

# Ordered list of pipeline steps surfaced to the UI.
RESEARCH_STEPS = [
    "Searching the web",
    "Fetching pages",
    "Filtering noise",
    "Extracting knowledge",
    "Deduplicating + updating graph",
    "Synthesizing",
]


def _now() -> datetime:
    return datetime.now(timezone.utc)


class JobRegistry:
    def __init__(self) -> None:
        self._jobs: dict[str, JobStatus] = {}
        self._order: list[str] = []

    def create(self, job_id: str, topic: str) -> JobStatus:
        job = JobStatus(
            job_id=job_id,
            topic=topic,
            state="pending",
            steps=[JobStep(label=s, state="pending") for s in RESEARCH_STEPS],
        )
        self._jobs[job_id] = job
        self._order.append(job_id)
        return job

    def get(self, job_id: str) -> Optional[JobStatus]:
        return self._jobs.get(job_id)

    def latest(self) -> Optional[JobStatus]:
        if not self._order:
            return None
        return self._jobs.get(self._order[-1])

    def start_step(self, job_id: str, index: int) -> None:
        job = self._jobs.get(job_id)
        if not job:
            return
        job.state = "running"
        if 0 <= index < len(job.steps):
            job.steps[index].state = "running"
            job.step = job.steps[index].label
        job.progress = round(index / max(1, len(job.steps)), 2)
        job.updated_at = _now()

    def complete_step(self, job_id: str, index: int, detail: str = "") -> None:
        job = self._jobs.get(job_id)
        if not job:
            return
        if 0 <= index < len(job.steps):
            job.steps[index].state = "completed"
            job.steps[index].detail = detail
        job.progress = round((index + 1) / max(1, len(job.steps)), 2)
        job.updated_at = _now()

    def complete(self, job_id: str, result: ResearchResult) -> None:
        job = self._jobs.get(job_id)
        if not job:
            return
        job.state = "completed"
        job.progress = 1.0
        job.result = result
        for step in job.steps:
            if step.state in ("pending", "running"):
                step.state = "completed"
        job.updated_at = _now()

    def fail(self, job_id: str, error: str, index: Optional[int] = None) -> None:
        job = self._jobs.get(job_id)
        if not job:
            return
        job.state = "failed"
        job.error = error
        if index is not None and 0 <= index < len(job.steps):
            job.steps[index].state = "error"
            job.steps[index].detail = error[:200]
        job.updated_at = _now()
