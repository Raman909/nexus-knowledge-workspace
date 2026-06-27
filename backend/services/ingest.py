"""Shared ingestion: dedup candidate nodes against the graph, then apply.

Used by both the research pipeline and the upload handler so the rules live in
one place:

- Empty index  -> add the whole batch directly (no search; FAISS would throw).
- sim > 0.85   -> reinforce the existing node (confidence up, add source, bump
                  reference count); drop the duplicate (remap its edges).
- 0.6–0.85     -> add as a new node flagged ``potential_duplicate_of``.
- contradiction (similar fact, opposite polarity) -> add the node AND a
  ``contradicts`` edge to the existing node; never delete either.
- otherwise    -> add as a new node.

Embeddings are computed once per batch and reused for both search and indexing.
"""

from __future__ import annotations

import logging
import re
from typing import Optional

from models.schemas import Contradiction, KnowledgeEdge, KnowledgeNode
from services.graph import GraphService
from services.vector import VectorService

logger = logging.getLogger("ingest")

SIM_HIGH = 0.85
SIM_LOW = 0.60

_NEGATIONS = {
    "not", "no", "never", "cannot", "false", "incorrect", "wrong",
    "isn't", "aren't", "doesn't", "don't", "didn't", "won't", "none", "fails",
}


def _polarity(text: str) -> bool:
    toks = set(re.findall(r"[a-z']+", (text or "").lower()))
    return bool(toks & _NEGATIONS)


def _looks_contradictory(a: str, b: str) -> bool:
    return _polarity(a) != _polarity(b)


async def ingest(
    graph: GraphService,
    vector: VectorService,
    nodes: list[KnowledgeNode],
    edges: list[KnowledgeEdge],
) -> dict:
    stats = {
        "added": 0,
        "updated": 0,
        "deprecated": 0,
        "contradictions": [],  # list[Contradiction]
        "ignored": [],
        "all_node_ids": [],     # canonical ids touched (added or reinforced)
        "added_node_ids": [],
    }
    if not nodes and not edges:
        return stats

    id_map: dict[str, str] = {}       # candidate id -> canonical graph id
    to_add: list[KnowledgeNode] = []
    pending_vecs: dict[str, list[float]] = {}  # canonical id -> vector to index
    extra_edges: list[KnowledgeEdge] = []

    empty = vector.is_empty()

    # Compute all candidate embeddings once.
    vecs: list[list[float]] = []
    if nodes:
        try:
            vecs = await vector.llm.embed_batch([n.content for n in nodes])
        except Exception as exc:  # noqa: BLE001 - degrade: add without dedup
            logger.warning("embed_batch failed during ingest (%s); adding without dedup", exc)
            vecs = []

    for i, node in enumerate(nodes):
        vec = vecs[i] if i < len(vecs) else None

        # No index yet, or embeddings unavailable -> add directly.
        if empty or vec is None:
            to_add.append(node)
            id_map[node.id] = node.id
            if vec is not None:
                pending_vecs[node.id] = vec
            stats["added"] += 1
            stats["added_node_ids"].append(node.id)
            stats["all_node_ids"].append(node.id)
            continue

        matches = vector.search_vector(vec, k=3)
        best_id, best_score = (matches[0] if matches else (None, 0.0))
        existing = graph.get_node(best_id) if best_id else None

        contradiction = (
            existing is not None
            and node.type == "fact"
            and existing.get("type") == "fact"
            and best_score >= SIM_LOW
            and _looks_contradictory(node.content, existing.get("content", ""))
        )

        if contradiction:
            to_add.append(node)
            id_map[node.id] = node.id
            pending_vecs[node.id] = vec
            extra_edges.append(
                KnowledgeEdge(source_id=node.id, target_id=best_id, relationship="contradicts")
            )
            stats["added"] += 1
            stats["added_node_ids"].append(node.id)
            stats["all_node_ids"].append(node.id)
            stats["contradictions"].append(
                Contradiction(
                    node_a=node.id,
                    node_b=best_id,
                    description=(
                        f"{node.content[:100]} ⟷ {existing.get('content', '')[:100]}"
                    ),
                )
            )
        elif best_score > SIM_HIGH:
            # Reinforce the existing node.
            cur_conf = float(existing.get("confidence", 0.5)) if existing else 0.5
            await graph.update_node(
                best_id,
                new_confidence=min(1.0, cur_conf + 0.05),
                add_sources=node.sources,
                bump_reference=True,
            )
            id_map[node.id] = best_id
            stats["updated"] += 1
            stats["all_node_ids"].append(best_id)
        elif best_score >= SIM_LOW:
            node.potential_duplicate_of = best_id
            to_add.append(node)
            id_map[node.id] = node.id
            pending_vecs[node.id] = vec
            stats["added"] += 1
            stats["added_node_ids"].append(node.id)
            stats["all_node_ids"].append(node.id)
        else:
            to_add.append(node)
            id_map[node.id] = node.id
            pending_vecs[node.id] = vec
            stats["added"] += 1
            stats["added_node_ids"].append(node.id)
            stats["all_node_ids"].append(node.id)

    # Remap edge endpoints to canonical ids; drop self-loops and dangling edges.
    final_edges: list[KnowledgeEdge] = []
    valid_ids = set(id_map.values())
    for e in list(edges) + extra_edges:
        s = id_map.get(e.source_id, e.source_id)
        t = id_map.get(e.target_id, e.target_id)
        if s == t:
            continue
        # keep edge if both endpoints are known (newly added or already in graph)
        if (s in valid_ids or graph.get_node(s)) and (t in valid_ids or graph.get_node(t)):
            final_edges.append(
                KnowledgeEdge(source_id=s, target_id=t, relationship=e.relationship,
                              weight=e.weight)
            )

    # Apply nodes + edges in one locked write.
    await graph.bulk_apply(to_add, final_edges)

    # Index the newly added nodes (reusing precomputed vectors).
    for nid, vec in pending_vecs.items():
        try:
            vector.add_vector(nid, vec)
        except Exception as exc:  # noqa: BLE001
            logger.warning("failed to index node %s: %s", nid, exc)

    return stats
