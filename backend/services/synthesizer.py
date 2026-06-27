"""Synthesis: turn a set of knowledge nodes into a narrative ResearchResult."""

from __future__ import annotations

import logging
from collections import defaultdict
from typing import Optional

from models.schemas import ConfidenceBreakdown, ResearchResult
from services.llm_provider import LLMProvider, parse_json

logger = logging.getLogger("synthesizer")

_SYSTEM = (
    "You are a research synthesis engine. You produce concise, well-grounded "
    "summaries from structured knowledge. Return valid JSON only, no markdown."
)

_MAX_ITEMS = 60


class Synthesizer:
    def __init__(self, llm: LLMProvider) -> None:
        self.llm = llm

    async def synthesize(
        self,
        topic: str,
        nodes: list[dict],
        sources: Optional[list[str]] = None,
        job_id: Optional[str] = None,
    ) -> ResearchResult:
        breakdown = self._confidence_breakdown(nodes)
        node_ids = [n["id"] for n in nodes]
        srcs = sorted({s for n in nodes for s in n.get("sources", [])} | set(sources or []))

        if not nodes:
            return ResearchResult(
                topic=topic,
                job_id=job_id,
                executive_summary="No knowledge was extracted for this topic.",
                confidence_breakdown=breakdown,
                node_ids=node_ids,
                sources=srcs,
            )

        digest = self._digest(nodes)
        prompt = (
            f'Synthesize what is known about "{topic}" from the following extracted '
            f"knowledge.\n\n{digest}\n\n"
            "Return JSON with this exact shape:\n"
            "{\n"
            '  "executive_summary": "3-5 paragraph summary",\n'
            '  "key_entities": ["..."],\n'
            '  "key_facts": ["..."],\n'
            '  "open_questions": ["..."],\n'
            '  "insights": ["non-obvious insights"]\n'
            "}"
        )
        try:
            raw = await self.llm.complete(prompt, system=_SYSTEM, json_mode=True)
            data = parse_json(raw)
        except Exception as exc:  # noqa: BLE001 - degrade to a deterministic summary
            logger.warning("synthesis failed (%s); using fallback summary", exc)
            data = self._fallback(topic, nodes)

        return ResearchResult(
            topic=topic,
            job_id=job_id,
            executive_summary=data.get("executive_summary", ""),
            key_entities=data.get("key_entities", []),
            key_facts=data.get("key_facts", []),
            open_questions=data.get("open_questions", []),
            insights=data.get("insights", []),
            confidence_breakdown=breakdown,
            node_ids=node_ids,
            sources=srcs,
        )

    # -- helpers -----------------------------------------------------------

    @staticmethod
    def _digest(nodes: list[dict]) -> str:
        by_type: dict[str, list[str]] = defaultdict(list)
        for n in nodes:
            if n.get("deprecated"):
                continue
            by_type[n.get("type", "fact")].append(
                f"- ({n.get('confidence', 0):.2f}) {n.get('content', '')[:200]}"
            )
        chunks = []
        for ntype, items in by_type.items():
            chunks.append(f"{ntype.upper()}S:\n" + "\n".join(items[:_MAX_ITEMS]))
        return "\n\n".join(chunks)

    @staticmethod
    def _confidence_breakdown(nodes: list[dict]) -> ConfidenceBreakdown:
        active = [n for n in nodes if not n.get("deprecated")]
        if not active:
            return ConfidenceBreakdown(overall=0.0, by_type={}, node_count=0)
        by_type_vals: dict[str, list[float]] = defaultdict(list)
        for n in active:
            by_type_vals[n.get("type", "fact")].append(float(n.get("confidence", 0.0)))
        by_type = {t: round(sum(v) / len(v), 3) for t, v in by_type_vals.items()}
        overall = round(
            sum(float(n.get("confidence", 0.0)) for n in active) / len(active), 3
        )
        return ConfidenceBreakdown(overall=overall, by_type=by_type, node_count=len(active))

    @staticmethod
    def _fallback(topic: str, nodes: list[dict]) -> dict:
        facts = [n["content"] for n in nodes if n.get("type") == "fact"][:10]
        entities = [n["content"] for n in nodes if n.get("type") == "entity"][:10]
        questions = [n["content"] for n in nodes if n.get("type") == "question"][:10]
        insights = [n["content"] for n in nodes if n.get("type") == "insight"][:10]
        return {
            "executive_summary": (
                f"Collected {len(nodes)} knowledge items about {topic}. "
                "(Automatic narrative synthesis was unavailable; showing extracted items.)"
            ),
            "key_entities": entities,
            "key_facts": facts,
            "open_questions": questions,
            "insights": insights,
        }
