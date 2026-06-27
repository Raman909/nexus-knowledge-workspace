"""Persistent store of chat responses, powering /api/knowledge/trace/{id}."""

from __future__ import annotations

from typing import Optional

from models.schemas import StoredResponse
from services.persistence import atomic_write_json, load_json, store_lock


class ResponseStore:
    def __init__(self, path) -> None:
        self.path = path
        self._data: dict[str, dict] = {}

    def load(self) -> None:
        self._data = load_json(self.path, {})

    async def add(self, response: StoredResponse) -> None:
        async with store_lock:
            self._data[response.response_id] = response.model_dump(mode="json")
            await atomic_write_json(self.path, self._data)

    def get(self, response_id: str) -> Optional[dict]:
        return self._data.get(response_id)
