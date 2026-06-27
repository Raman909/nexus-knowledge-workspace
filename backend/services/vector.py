"""FAISS vector index for semantic dedup / retrieval.

Embeddings come from the LLM gateway (``llm_provider.embed``), so the vector
dimension depends on the active provider (HF MiniLM = 384, Gemini
text-embedding-004 = 768). The index is rebuilt from the graph on startup and is
never persisted, so a provider switch + restart cleanly re-embeds everything.

Cosine similarity = inner product over L2-normalized vectors (IndexFlatIP).
``IndexIDMap2`` lets us add / remove by a stable integer id mapped to a node uuid.
"""

from __future__ import annotations

import logging
from typing import Optional

import faiss
import numpy as np

logger = logging.getLogger("vector")


class VectorService:
    def __init__(self, llm) -> None:
        self.llm = llm
        self.index: Optional[faiss.Index] = None
        self.dim: Optional[int] = None
        self._int_to_uuid: dict[int, str] = {}
        self._uuid_to_int: dict[str, int] = {}
        self._counter = 0

    def is_empty(self) -> bool:
        return self.index is None or self.index.ntotal == 0

    # -- index management --------------------------------------------------

    def _ensure_index(self, dim: int) -> None:
        if self.index is None:
            self.dim = dim
            self.index = faiss.IndexIDMap2(faiss.IndexFlatIP(dim))

    def _add_vec_sync(self, uuid: str, vec: list[float]) -> None:
        arr = np.asarray([vec], dtype="float32")
        self._ensure_index(arr.shape[1])
        if arr.shape[1] != self.dim:
            logger.warning("Skipping embed for %s: dim %d != index dim %d", uuid,
                           arr.shape[1], self.dim)
            return
        faiss.normalize_L2(arr)
        if uuid in self._uuid_to_int:
            self._remove_sync(uuid)
        iid = self._counter
        self._counter += 1
        self.index.add_with_ids(arr, np.asarray([iid], dtype="int64"))
        self._int_to_uuid[iid] = uuid
        self._uuid_to_int[uuid] = iid

    def _remove_sync(self, uuid: str) -> None:
        iid = self._uuid_to_int.get(uuid)
        if iid is None or self.index is None:
            return
        self.index.remove_ids(np.asarray([iid], dtype="int64"))
        self._uuid_to_int.pop(uuid, None)
        self._int_to_uuid.pop(iid, None)

    # -- public API --------------------------------------------------------

    async def add(self, uuid: str, text: str) -> None:
        vec = await self.llm.embed(text)
        self._add_vec_sync(uuid, vec)

    async def add_many(self, items: list[tuple[str, str]]) -> None:
        """items: list of (uuid, text)."""
        if not items:
            return
        texts = [t for _u, t in items]
        vecs = await self.llm.embed_batch(texts)
        for (uuid, _t), v in zip(items, vecs):
            self._add_vec_sync(uuid, v)

    async def remove(self, uuid: str) -> None:
        self._remove_sync(uuid)

    async def search(self, text: str, k: int = 5) -> list[tuple[str, float]]:
        if self.is_empty():
            return []
        vec = await self.llm.embed(text)
        return self.search_vector(vec, k)

    def search_vector(self, vec: list[float], k: int = 5) -> list[tuple[str, float]]:
        """Search with an already-computed embedding (avoids re-embedding)."""
        if self.is_empty():
            return []
        arr = np.asarray([vec], dtype="float32")
        if arr.shape[1] != self.dim:
            return []
        faiss.normalize_L2(arr)
        k = min(k, self.index.ntotal)
        scores, ids = self.index.search(arr, k)
        out: list[tuple[str, float]] = []
        for score, iid in zip(scores[0], ids[0]):
            if iid == -1:
                continue
            uuid = self._int_to_uuid.get(int(iid))
            if uuid is not None:
                out.append((uuid, float(score)))
        return out

    def add_vector(self, uuid: str, vec: list[float]) -> None:
        """Add an already-computed embedding to the index (sync)."""
        self._add_vec_sync(uuid, vec)

    async def rebuild_from_graph(self, nodes: list[dict]) -> None:
        self.index = None
        self.dim = None
        self._int_to_uuid = {}
        self._uuid_to_int = {}
        self._counter = 0
        active = [n for n in nodes if not n.get("deprecated")]
        if not active:
            logger.info("Vector index empty (no nodes to embed).")
            return
        try:
            await self.add_many([(n["id"], n.get("content", "")) for n in active])
            logger.info("Rebuilt vector index: %d vectors (dim=%s)",
                        0 if self.index is None else self.index.ntotal, self.dim)
        except Exception as exc:  # noqa: BLE001 - never block startup on embeddings
            logger.warning("Vector rebuild failed (%s); starting with empty index.", exc)
            self.index = None
            self.dim = None
