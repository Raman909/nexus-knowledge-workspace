"""Research endpoints: start a job, poll status, fetch persisted results."""

from __future__ import annotations

import uuid
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException

from dependencies import get_jobs, get_research_store, get_researcher
from models.schemas import ResearchRequest
from services.jobs import JobRegistry
from services.research_store import ResearchStore

router = APIRouter(tags=["research"])


@router.post("/research")
async def start_research(
    req: ResearchRequest,
    jobs: JobRegistry = Depends(get_jobs),
    researcher=Depends(get_researcher),
) -> dict:
    topic = (req.topic or "").strip()
    if not topic:
        raise HTTPException(status_code=400, detail="topic is required")
    job_id = str(uuid.uuid4())
    jobs.create(job_id, topic)
    researcher.launch(job_id, topic)
    return {"job_id": job_id, "topic": topic, "state": "pending"}


@router.get("/research/status")
async def research_status(
    job_id: Optional[str] = None,
    jobs: JobRegistry = Depends(get_jobs),
) -> dict:
    job = jobs.get(job_id) if job_id else jobs.latest()
    if job is None:
        return {"job_id": None, "state": "idle", "steps": [], "progress": 0.0,
                "result": None, "done": True}
    return {**job.model_dump(mode="json"), "done": job.state in ("completed", "failed")}


@router.get("/research/results")
async def research_results(
    topic: str,
    store: ResearchStore = Depends(get_research_store),
) -> dict:
    result = store.get_by_topic(topic)
    if result is None:
        raise HTTPException(status_code=404, detail="No research found for this topic")
    return result
