"""LLM-based knowledge extractor.

Turns a chunk of text into KnowledgeNode + KnowledgeEdge candidates. It is pure:
it returns the nodes/edges (with fresh UUIDs) and does NOT touch the graph or the
vector index — the caller (researcher / upload) owns dedup and persistence.
"""

from __future__ import annotations

import logging
from typing import Optional

from models.schemas import (
    ExtractionResult,
    KnowledgeEdge,
    KnowledgeNode,
)
from services.llm_provider import LLMProvider, parse_json

logger = logging.getLogger("extractor")

_MAX_CHARS = 3500

_SYSTEM = (
    "You are a knowledge extraction engine. Extract structured knowledge from text. "
    "Always return valid JSON only, no markdown."
)

_IMPORTANCE_CONF = {"high": 0.8, "medium": 0.5, "low": 0.3}


class Extractor:
    def __init__(self, llm: LLMProvider) -> None:
        self.llm = llm

    async def extract(
        self, text: str, topic: str, source: Optional[str] = None
    ) -> tuple[list[KnowledgeNode], list[KnowledgeEdge], ExtractionResult]:
        snippet = (text or "")[:_MAX_CHARS]
        prompt = self._build_prompt(snippet, topic)
        raw = await self.llm.complete(prompt, system=_SYSTEM, json_mode=True)
        data = parse_json(raw)
        result = ExtractionResult(**data) if isinstance(data, dict) else ExtractionResult()
        nodes, edges = self._to_graph(result, topic, source)
        return nodes, edges, result

    # -- prompt ------------------------------------------------------------

    @staticmethod
    def _build_prompt(text: str, topic: str) -> str:
        return (
            f'Extract from this text about "{topic}":\n\n{text}\n\n'
            "Return JSON with this exact structure:\n"
            "{\n"
            '  "entities": [{"name": "", "type": "", "description": "", "confidence": 0.0}],\n'
            '  "facts": [{"claim": "", "confidence": 0.0, "evidence_quote": ""}],\n'
            '  "relationships": [{"from": "", "to": "", "relationship_type": "", '
            '"description": ""}],\n'
            '  "decisions": [{"decision": "", "rationale": "", "confidence": 0.0}],\n'
            '  "questions": [{"question": "", "importance": "high|medium|low"}],\n'
            '  "insights": [{"insight": "", "type": "obvious|non_obvious", '
            '"confidence": 0.0}],\n'
            '  "noise_elements": [{"element": "", "reason_excluded": ""}]\n'
            "}\n"
            "Only include items actually supported by the text. Use [] for empty categories. "
            "Include AT MOST 8 items per category and keep every string under 200 characters "
            "so the JSON stays compact and complete."
        )

    # -- conversion --------------------------------------------------------

    def _to_graph(
        self, result: ExtractionResult, topic: str, source: Optional[str]
    ) -> tuple[list[KnowledgeNode], list[KnowledgeEdge]]:
        nodes: list[KnowledgeNode] = []
        edges: list[KnowledgeEdge] = []
        srcs = [source] if source else []
        name_to_id: dict[str, str] = {}

        def make(
            ntype: str,
            content: str,
            confidence: float,
            supporting: Optional[list[str]] = None,
        ) -> KnowledgeNode:
            node = KnowledgeNode(
                type=ntype,
                content=content,
                confidence=float(max(0.0, min(1.0, confidence))),
                sources=list(srcs),
                topics=[topic],
                supporting_evidence=supporting or [],
            )
            nodes.append(node)
            return node

        # Entities
        for e in result.entities:
            content = e.name if not e.description else f"{e.name}: {e.description}"
            node = make("entity", content, e.confidence)
            name_to_id.setdefault(e.name.lower().strip(), node.id)

        # Facts (+ evidence nodes for quotes)
        for f in result.facts:
            ev_ids: list[str] = []
            if f.evidence_quote:
                ev = make("evidence", f.evidence_quote, f.confidence)
                ev_ids.append(ev.id)
            fact = make("fact", f.claim, f.confidence, supporting=ev_ids)
            for ev_id in ev_ids:
                edges.append(
                    KnowledgeEdge(source_id=ev_id, target_id=fact.id, relationship="supports")
                )

        # Decisions
        for d in result.decisions:
            content = d.decision if not d.rationale else f"{d.decision} — rationale: {d.rationale}"
            make("decision", content, d.confidence)

        # Questions
        for q in result.questions:
            make("question", q.question, _IMPORTANCE_CONF.get((q.importance or "medium"), 0.5))

        # Insights
        for i in result.insights:
            make("insight", i.insight, i.confidence)

        # Relationships between entities (resolve names; create stub entities if missing)
        for r in result.relationships:
            src_id = self._resolve(r.from_, name_to_id, nodes, topic, srcs)
            tgt_id = self._resolve(r.to, name_to_id, nodes, topic, srcs)
            if src_id and tgt_id and src_id != tgt_id:
                edges.append(
                    KnowledgeEdge(
                        source_id=src_id,
                        target_id=tgt_id,
                        relationship=(r.relationship_type or "relates_to"),
                    )
                )

        return nodes, edges

    @staticmethod
    def _resolve(
        name: str,
        name_to_id: dict[str, str],
        nodes: list[KnowledgeNode],
        topic: str,
        srcs: list[str],
    ) -> Optional[str]:
        if not name:
            return None
        key = name.lower().strip()
        if key in name_to_id:
            return name_to_id[key]
        stub = KnowledgeNode(type="entity", content=name, confidence=0.4, sources=list(srcs),
                             topics=[topic])
        nodes.append(stub)
        name_to_id[key] = stub.id
        return stub.id
