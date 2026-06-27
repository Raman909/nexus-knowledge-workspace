"""Registry of original sources (URLs / uploaded files) keyed by source URL/id.

Nodes store source URLs in ``node.sources``; this registry holds the metadata
(title, type, when fetched) so lineage/trace can resolve a URL to a real source.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from services.persistence import atomic_write_json, load_json, store_lock


class SourceRegistry:
    def __init__(self, path) -> None:
        self.path = path
        self._data: dict[str, dict] = {}

    def load(self) -> None:
        self._data = load_json(self.path, {})

    async def register(
        self, source: str, title: str = "", source_type: str = "web"
    ) -> str:
        """Register (or refresh) a source; returns the source key (the URL/id)."""
        async with store_lock:
            existing = self._data.get(source, {})
            self._data[source] = {
                "source": source,
                "title": title or existing.get("title", ""),
                "type": source_type or existing.get("type", "web"),
                "first_seen": existing.get(
                    "first_seen", datetime.now(timezone.utc).isoformat()
                ),
                "last_seen": datetime.now(timezone.utc).isoformat(),
                "reference_count": int(existing.get("reference_count", 0)) + 1,
            }
            await atomic_write_json(self.path, self._data)
        return source

    def get(self, source: str) -> Optional[dict]:
        return self._data.get(source)

    def all(self) -> dict[str, dict]:
        return self._data
