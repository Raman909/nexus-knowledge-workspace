"""Persists completed research syntheses so they survive a restart.

The graph already persists, but the narrative ResearchResult (executive summary,
insights, etc.) otherwise would not. Indexed by topic (latest wins) and by job id.
"""

from __future__ import annotations

from typing import Optional

from models.schemas import ResearchResult
from services.persistence import atomic_write_json, load_json, store_lock


class ResearchStore:
    def __init__(self, path) -> None:
        self.path = path
        self._by_topic: dict[str, dict] = {}
        self._by_job: dict[str, dict] = {}

    def load(self) -> None:
        data = load_json(self.path, {"by_topic": {}, "by_job": {}})
        self._by_topic = data.get("by_topic", {})
        self._by_job = data.get("by_job", {})

    async def save(self, result: ResearchResult) -> None:
        payload = result.model_dump(mode="json")
        async with store_lock:
            self._by_topic[result.topic.lower().strip()] = payload
            if result.job_id:
                self._by_job[result.job_id] = payload
            await atomic_write_json(
                self.path, {"by_topic": self._by_topic, "by_job": self._by_job}
            )

    def get_by_topic(self, topic: str) -> Optional[dict]:
        return self._by_topic.get((topic or "").lower().strip())

    def get_by_job(self, job_id: str) -> Optional[dict]:
        return self._by_job.get(job_id)

    def all_topics(self) -> list[str]:
        return list(self._by_topic.keys())
