"""Knowledge graph backed by NetworkX + JSON file persistence.

The graph is the single source of truth for knowledge. Every mutation persists
to ``graph.json`` atomically under the shared store lock. A ``MultiDiGraph`` is
used so two nodes can be joined by more than one relationship (e.g. both
``relates_to`` and ``contradicts``).
"""

from __future__ import annotations

import logging
from collections import deque
from typing import Any, Optional

import networkx as nx

from models.schemas import KnowledgeEdge, KnowledgeNode
from services.persistence import atomic_write_json, load_json, store_lock

logger = logging.getLogger("graph")

_LINEAGE_RELATIONSHIPS = {"supports", "contradicts", "relates_to", "depends_on"}


class GraphService:
    def __init__(self, path) -> None:
        self.path = path
        self.g = nx.MultiDiGraph()

    # -- load / persist ----------------------------------------------------

    def load(self) -> None:
        data = load_json(self.path, {"nodes": [], "edges": []})
        self.g = nx.MultiDiGraph()
        for node in data.get("nodes", []):
            self.g.add_node(node["id"], **{"data": node})
        for edge in data.get("edges", []):
            src = edge.get("source") or edge.get("source_id")
            tgt = edge.get("target") or edge.get("target_id")
            if src is None or tgt is None:
                continue
            self.g.add_edge(
                src,
                tgt,
                relationship=edge.get("relationship", "relates_to"),
                weight=edge.get("weight", 1.0),
            )
        logger.info("Loaded graph: %d nodes, %d edges", self.g.number_of_nodes(),
                    self.g.number_of_edges())

    async def _persist_unlocked(self) -> None:
        await atomic_write_json(self.path, self.to_dict())

    # -- mutations ---------------------------------------------------------

    async def add_node(self, node: KnowledgeNode) -> dict:
        async with store_lock:
            data = self._node_to_dict(node)
            self.g.add_node(data["id"], data=data)
            await self._persist_unlocked()
            return data

    async def add_edge(self, edge: KnowledgeEdge) -> None:
        async with store_lock:
            self._add_edge_unlocked(edge)
            await self._persist_unlocked()

    def _add_edge_unlocked(self, edge: KnowledgeEdge) -> None:
        # Tolerate edges to nodes that don't exist yet by creating placeholders.
        for nid in (edge.source_id, edge.target_id):
            if nid not in self.g:
                self.g.add_node(nid, data={"id": nid, "type": "entity", "content": nid,
                                           "confidence": 0.3, "sources": []})
        self.g.add_edge(edge.source_id, edge.target_id,
                        relationship=edge.relationship, weight=edge.weight)

    async def bulk_apply(self, nodes: list[KnowledgeNode], edges: list[KnowledgeEdge]) -> None:
        """Add many nodes/edges under a single lock acquisition + one persist."""
        async with store_lock:
            for node in nodes:
                data = self._node_to_dict(node)
                self.g.add_node(data["id"], data=data)
            for edge in edges:
                self._add_edge_unlocked(edge)
            await self._persist_unlocked()

    async def update_node(
        self,
        node_id: str,
        new_content: Optional[str] = None,
        new_confidence: Optional[float] = None,
        add_sources: Optional[list[str]] = None,
        bump_reference: bool = False,
    ) -> Optional[dict]:
        async with store_lock:
            if node_id not in self.g:
                return None
            data = self.g.nodes[node_id]["data"]
            if new_content is not None:
                data["content"] = new_content
            if new_confidence is not None:
                data["confidence"] = max(0.0, min(1.0, new_confidence))
            if add_sources:
                merged = list(dict.fromkeys((data.get("sources") or []) + add_sources))
                data["sources"] = merged
            if bump_reference:
                data["reference_count"] = int(data.get("reference_count", 1)) + 1
            from datetime import datetime, timezone

            data["updated_at"] = datetime.now(timezone.utc).isoformat()
            self.g.nodes[node_id]["data"] = data
            await self._persist_unlocked()
            return data

    async def deprecate_node(self, node_id: str, reason: str = "") -> Optional[dict]:
        async with store_lock:
            if node_id not in self.g:
                return None
            data = self.g.nodes[node_id]["data"]
            data["deprecated"] = True
            data["deprecation_reason"] = reason
            from datetime import datetime, timezone

            data["updated_at"] = datetime.now(timezone.utc).isoformat()
            self.g.nodes[node_id]["data"] = data
            await self._persist_unlocked()
            return data

    # -- reads -------------------------------------------------------------

    def get_node(self, node_id: str) -> Optional[dict]:
        if node_id not in self.g:
            return None
        return self.g.nodes[node_id]["data"]

    def get_all_nodes(self) -> list[dict]:
        return [self.g.nodes[n]["data"] for n in self.g.nodes]

    def get_all_edges(self) -> list[dict]:
        edges = []
        for s, t, attrs in self.g.edges(data=True):
            edges.append(
                {
                    "source": s,
                    "target": t,
                    "relationship": attrs.get("relationship", "relates_to"),
                    "weight": attrs.get("weight", 1.0),
                }
            )
        return edges

    def get_neighbors(self, node_id: str) -> list[dict]:
        if node_id not in self.g:
            return []
        out = []
        seen = set()
        for _s, t, attrs in self.g.out_edges(node_id, data=True):
            if t in self.g and t not in seen:
                out.append({"node": self.g.nodes[t]["data"], "relationship":
                            attrs.get("relationship"), "direction": "out"})
                seen.add(t)
        for s, _t, attrs in self.g.in_edges(node_id, data=True):
            if s in self.g and s not in seen:
                out.append({"node": self.g.nodes[s]["data"], "relationship":
                            attrs.get("relationship"), "direction": "in"})
                seen.add(s)
        return out

    def find_contradictions(self) -> list[dict]:
        pairs = []
        seen = set()
        for s, t, attrs in self.g.edges(data=True):
            if attrs.get("relationship") == "contradicts":
                key = tuple(sorted((s, t)))
                if key in seen:
                    continue
                seen.add(key)
                a = self.get_node(s)
                b = self.get_node(t)
                pairs.append(
                    {
                        "node_a": s,
                        "node_b": t,
                        "description": (
                            f"{(a or {}).get('content', s)[:120]} ⟷ "
                            f"{(b or {}).get('content', t)[:120]}"
                        ),
                    }
                )
        return pairs

    def get_subgraph(self, topic: str) -> list[dict]:
        topic_l = (topic or "").lower().strip()
        matches = []
        for n in self.g.nodes:
            data = self.g.nodes[n]["data"]
            topics = [x.lower() for x in data.get("topics", [])]
            if (topic_l and topic_l in topics) or (topic_l and topic_l in
                                                   data.get("content", "").lower()):
                matches.append(data)
        return matches

    def get_lineage(self, node_id: str, max_depth: int = 5) -> dict:
        root = self.get_node(node_id)
        if root is None:
            return {}
        visited = {node_id}
        evidence: list[dict] = []
        all_sources: set[str] = set(root.get("sources", []))

        queue: deque[tuple[str, int]] = deque([(node_id, 0)])
        while queue:
            current, depth = queue.popleft()
            if depth >= max_depth:
                continue
            cur_data = self.get_node(current)
            if not cur_data:
                continue
            # Explicit evidence id lists on the node.
            related_ids = list(cur_data.get("supporting_evidence", [])) + list(
                cur_data.get("contradicting_evidence", [])
            )
            # Edges of lineage-relevant types (both directions).
            for _s, t, attrs in self.g.out_edges(current, data=True):
                if attrs.get("relationship") in _LINEAGE_RELATIONSHIPS:
                    related_ids.append(t)
            for s, _t, attrs in self.g.in_edges(current, data=True):
                if attrs.get("relationship") in _LINEAGE_RELATIONSHIPS:
                    related_ids.append(s)

            for rid in related_ids:
                if rid in visited:
                    continue
                visited.add(rid)
                ev = self.get_node(rid)
                if not ev:
                    continue
                srcs = ev.get("sources", [])
                all_sources.update(srcs)
                evidence.append(
                    {
                        "node_id": rid,
                        "type": ev.get("type"),
                        "content": ev.get("content"),
                        "confidence": ev.get("confidence"),
                        "sources": srcs,
                    }
                )
                queue.append((rid, depth + 1))

        return {
            "node": {
                "node_id": node_id,
                "type": root.get("type"),
                "content": root.get("content"),
                "confidence": root.get("confidence"),
                "sources": root.get("sources", []),
            },
            "evidence": evidence,
            "all_source_urls": sorted(all_sources),
        }

    def to_dict(self) -> dict:
        return {"nodes": self.get_all_nodes(), "edges": self.get_all_edges()}

    # -- helpers -----------------------------------------------------------

    @staticmethod
    def _node_to_dict(node: KnowledgeNode | dict) -> dict:
        if isinstance(node, dict):
            return node
        return node.model_dump(mode="json")
