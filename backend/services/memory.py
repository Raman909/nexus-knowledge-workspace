"""Long-term memory that evolves rather than just accumulating.

memory.json shape::

    {
      "sessions": [MemoryEntry, ...],
      "global_learnings": [GlobalLearning, ...],
      "topic_index": {"topic": [node_id, ...]}
    }

Evolution rules:
- A new learning that matches an existing one reinforces it (reference_count +1,
  confidence nudged up); reference_count >= 3 flags it "reinforced".
- A learning flagged as contradicting an existing one is added with
  ``flagged_contradiction=True`` and the existing one is flagged too — never
  silently overwritten.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import Optional

from models.schemas import GlobalLearning, MemoryEntry
from services.persistence import atomic_write_json, load_json, store_lock

logger = logging.getLogger("memory")

_STOPWORDS = {
    "the", "a", "an", "and", "or", "of", "to", "in", "is", "are", "for", "on",
    "with", "that", "this", "it", "as", "by", "be", "at", "from", "was", "were",
}
_REINFORCE_THRESHOLD = 3


def _tokens(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", (text or "").lower()) if w not in _STOPWORDS}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class MemoryService:
    def __init__(self, path, llm=None) -> None:
        self.path = path
        self.llm = llm
        self.sessions: list[dict] = []
        self.global_learnings: list[dict] = []
        self.topic_index: dict[str, list[str]] = {}

    def load(self) -> None:
        data = load_json(self.path, {})
        self.sessions = data.get("sessions", [])
        self.global_learnings = data.get("global_learnings", [])
        self.topic_index = data.get("topic_index", {})

    async def _persist(self) -> None:
        await atomic_write_json(
            self.path,
            {
                "sessions": self.sessions,
                "global_learnings": self.global_learnings,
                "topic_index": self.topic_index,
            },
        )

    # -- sessions ----------------------------------------------------------

    async def save_session(
        self,
        session_id: str,
        topic: str,
        summary: str,
        key_learnings: list[str],
        node_ids: Optional[list[str]] = None,
    ) -> None:
        async with store_lock:
            entry = MemoryEntry(
                session_id=session_id, topic=topic, summary=summary,
                key_learnings=key_learnings,
            )
            self.sessions.append(entry.model_dump(mode="json"))
            for learning in key_learnings:
                self._absorb_learning(learning, topic)
            if node_ids:
                idx = self.topic_index.setdefault(topic.lower().strip(), [])
                for nid in node_ids:
                    if nid not in idx:
                        idx.append(nid)
            await self._persist()

    def get_topic_history(self, topic: str) -> dict:
        t = topic.lower().strip()
        sessions = [s for s in self.sessions if s.get("topic", "").lower().strip() == t]
        return {"topic": topic, "sessions": sessions, "node_ids": self.topic_index.get(t, [])}

    # -- learnings (evolution) --------------------------------------------

    def _absorb_learning(
        self, content: str, topic: Optional[str] = None, node_id: Optional[str] = None,
        contradicts: bool = False,
    ) -> dict:
        match = self._find_similar(content)
        if match is not None and not contradicts:
            match["reference_count"] = int(match.get("reference_count", 1)) + 1
            match["confidence"] = min(1.0, float(match.get("confidence", 0.5)) + 0.05)
            if match["reference_count"] >= _REINFORCE_THRESHOLD:
                match["reinforced"] = True
            match["updated_at"] = _now()
            return match
        learning = GlobalLearning(
            content=content, topic=topic, node_id=node_id,
            flagged_contradiction=contradicts,
        ).model_dump(mode="json")
        if contradicts and match is not None:
            match["flagged_contradiction"] = True
            match["updated_at"] = _now()
        self.global_learnings.append(learning)
        return learning

    async def add_learning(
        self, content: str, topic: Optional[str] = None, node_id: Optional[str] = None,
        contradicts: bool = False,
    ) -> dict:
        async with store_lock:
            learning = self._absorb_learning(content, topic, node_id, contradicts)
            await self._persist()
            return learning

    def _find_similar(self, content: str, threshold: float = 0.6) -> Optional[dict]:
        ct = _tokens(content)
        if not ct:
            return None
        best, best_score = None, 0.0
        for learning in self.global_learnings:
            lt = _tokens(learning.get("content", ""))
            if not lt:
                continue
            score = len(ct & lt) / len(ct | lt)
            if score > best_score:
                best, best_score = learning, score
        return best if best_score >= threshold else None

    async def update_learning(self, learning_id: str, new_info: str) -> Optional[dict]:
        async with store_lock:
            for learning in self.global_learnings:
                if learning.get("id") == learning_id:
                    learning["content"] = new_info
                    learning["updated_at"] = _now()
                    await self._persist()
                    return learning
        return None

    async def deprecate_learning(self, learning_id: str, reason: str = "") -> Optional[dict]:
        async with store_lock:
            for learning in self.global_learnings:
                if learning.get("id") == learning_id:
                    learning["deprecated"] = True
                    learning["deprecation_reason"] = reason
                    learning["updated_at"] = _now()
                    await self._persist()
                    return learning
        return None

    # -- retrieval ---------------------------------------------------------

    def get_relevant_memory(self, query: str, k: int = 5) -> list[dict]:
        qt = _tokens(query)
        if not qt:
            return []
        scored = []
        for learning in self.global_learnings:
            if learning.get("deprecated"):
                continue
            lt = _tokens(learning.get("content", ""))
            if not lt:
                continue
            score = len(qt & lt) / len(qt | lt)
            if score > 0:
                scored.append((score, learning))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [learning for _s, learning in scored[:k]]

    def memory_context_for_chat(self, query: str, k: int = 5) -> str:
        relevant = self.get_relevant_memory(query, k)
        if not relevant:
            return ""
        lines = []
        for learning in relevant:
            tag = " [reinforced]" if learning.get("reinforced") else ""
            warn = " [contradiction-flagged]" if learning.get("flagged_contradiction") else ""
            lines.append(f"- {learning.get('content', '')}{tag}{warn}")
        return "Based on prior research:\n" + "\n".join(lines)

    def summary(self) -> dict:
        return {
            "session_count": len(self.sessions),
            "learning_count": len(self.global_learnings),
            "reinforced_count": sum(1 for x in self.global_learnings if x.get("reinforced")),
            "flagged_contradictions": sum(
                1 for x in self.global_learnings if x.get("flagged_contradiction")
            ),
            "topics": list(self.topic_index.keys()),
            "recent_sessions": self.sessions[-10:],
            "top_learnings": sorted(
                self.global_learnings,
                key=lambda x: x.get("reference_count", 1),
                reverse=True,
            )[:10],
        }
