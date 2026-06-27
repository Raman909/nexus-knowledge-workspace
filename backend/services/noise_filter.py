"""LLM-based noise filter: decide whether a page is relevant and pull key claims."""

from __future__ import annotations

import logging

from models.schemas import NoiseFilterResult
from services.llm_provider import LLMProvider, parse_json

logger = logging.getLogger("noise_filter")

_MAX_CHARS = 6000

_SYSTEM = (
    "You are a content relevance and noise-detection engine. "
    "You always return valid JSON only, no markdown, no commentary."
)


class NoiseFilter:
    def __init__(self, llm: LLMProvider) -> None:
        self.llm = llm

    async def filter(self, text: str, topic: str) -> NoiseFilterResult:
        snippet = (text or "")[:_MAX_CHARS]
        prompt = (
            f"Given the following content about \"{topic}\", assess it.\n\n"
            f"CONTENT:\n{snippet}\n\n"
            "Return JSON with this exact shape:\n"
            "{\n"
            '  "relevant": true/false,\n'
            '  "relevance_score": 0.0-1.0,\n'
            '  "key_claims": ["..."],\n'
            '  "reason": "short reason for the relevance decision"\n'
            "}"
        )
        try:
            raw = await self.llm.complete(prompt, system=_SYSTEM, json_mode=True)
            data = parse_json(raw)
            return NoiseFilterResult(**data)
        except Exception as exc:  # noqa: BLE001 - fail open: keep content on LLM hiccup
            logger.warning("noise filter failed (%s); treating page as relevant", exc)
            return NoiseFilterResult(
                relevant=True, relevance_score=0.5, key_claims=[], reason="filter-error-fail-open"
            )
