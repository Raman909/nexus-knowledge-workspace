"""Autonomous research pipeline.

topic -> Tavily search -> fetch pages -> noise filter -> extract -> dedup/apply
-> synthesize -> persist (graph already saved; ResearchStore + memory). Progress
is reported into the JobRegistry after each step so the UI can poll it.
"""

from __future__ import annotations

import asyncio
import logging
import os
from typing import Optional

import httpx

from models.schemas import KnowledgeEdge, KnowledgeNode, ResearchResult
from services.extractor import Extractor
from services.fetcher import fetch_page, word_count
from services.ingest import ingest
from services.noise_filter import NoiseFilter
from services.synthesizer import Synthesizer

logger = logging.getLogger("researcher")

MIN_WORDS = 200
MAX_RESULTS = 10


class Researcher:
    def __init__(self, graph, vector, memory, sources, jobs, research_store, llm) -> None:
        self.graph = graph
        self.vector = vector
        self.memory = memory
        self.sources = sources
        self.jobs = jobs
        self.research_store = research_store
        self.llm = llm
        self.noise = NoiseFilter(llm)
        self.extractor = Extractor(llm)
        self.synthesizer = Synthesizer(llm)
        self._tasks: set[asyncio.Task] = set()

    def launch(self, job_id: str, topic: str) -> None:
        """Start the pipeline as a tracked background task."""
        task = asyncio.create_task(self.run(job_id, topic))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def run(self, job_id: str, topic: str) -> None:
        try:
            await self._run(job_id, topic)
        except Exception as exc:  # noqa: BLE001 - never let the task die silently
            logger.exception("research job %s failed", job_id)
            self.jobs.fail(job_id, str(exc))

    async def _run(self, job_id: str, topic: str) -> None:
        # Step 0 — search
        self.jobs.start_step(job_id, 0)
        results = await self._tavily_search(topic)
        self.jobs.complete_step(job_id, 0, f"{len(results)} results")

        # Step 1 — fetch
        self.jobs.start_step(job_id, 1)
        pages = await self._fetch_pages(results)
        self.jobs.complete_step(job_id, 1, f"{len(pages)} pages fetched")

        # Step 2 — noise filter
        self.jobs.start_step(job_id, 2)
        relevant = await self._filter(pages, topic)
        self.jobs.complete_step(job_id, 2, f"{len(relevant)} relevant")

        # Step 3 — extraction
        self.jobs.start_step(job_id, 3)
        nodes, edges = await self._extract(relevant, topic)
        self.jobs.complete_step(job_id, 3, f"{len(nodes)} nodes")

        # Step 4 — dedup + graph
        self.jobs.start_step(job_id, 4)
        stats = await ingest(self.graph, self.vector, nodes, edges)
        self.jobs.complete_step(
            job_id, 4, f"+{stats['added']} new, {stats['updated']} reinforced"
        )

        # Step 5 — synthesis
        self.jobs.start_step(job_id, 5)
        touched = [self.graph.get_node(nid) for nid in stats["all_node_ids"]]
        touched = [n for n in touched if n]
        all_sources = sorted({s for n in touched for s in n.get("sources", [])})
        result = await self.synthesizer.synthesize(
            topic, touched, sources=all_sources, job_id=job_id
        )
        await self.research_store.save(result)
        await self.memory.save_session(
            session_id=job_id,
            topic=topic,
            summary=result.executive_summary,
            key_learnings=(result.key_facts or [])[:8] + (result.insights or [])[:4],
            node_ids=stats["all_node_ids"],
        )
        self.jobs.complete_step(job_id, 5, "done")
        self.jobs.complete(job_id, result)

    # -- steps -------------------------------------------------------------

    async def _tavily_search(self, topic: str) -> list[dict]:
        api_key = os.getenv("TAVILY_API_KEY", "").strip()
        if not api_key:
            raise RuntimeError("TAVILY_API_KEY is not set. Add it to your .env file.")

        def _do() -> list[dict]:
            from tavily import TavilyClient

            client = TavilyClient(api_key=api_key)
            resp = client.search(
                query=topic, max_results=MAX_RESULTS, search_depth="advanced"
            )
            return resp.get("results", [])

        return await asyncio.to_thread(_do)

    async def _fetch_pages(self, results: list[dict]) -> list[dict]:
        pages: list[dict] = []
        async with httpx.AsyncClient() as client:
            fetched = await asyncio.gather(
                *[fetch_page(client, r.get("url", "")) for r in results if r.get("url")],
                return_exceptions=True,
            )
        for r, out in zip([r for r in results if r.get("url")], fetched):
            url = r.get("url", "")
            title = r.get("title", "")
            text = ""
            if isinstance(out, tuple) and out:
                text, fetched_title = out
                title = title or fetched_title
            # Fall back to Tavily's snippet if the fetch was thin/failed.
            if word_count(text) < MIN_WORDS:
                snippet = r.get("content", "") or r.get("raw_content", "") or ""
                if word_count(snippet) > word_count(text):
                    text = snippet
            pages.append({"url": url, "title": title, "text": text})
        return pages

    async def _filter(self, pages: list[dict], topic: str) -> list[dict]:
        kept: list[dict] = []
        for page in pages:
            if word_count(page["text"]) < MIN_WORDS:
                continue  # noise: too thin
            verdict = await self.noise.filter(page["text"], topic)
            if verdict.relevant and verdict.relevance_score >= 0.3:
                page["key_claims"] = verdict.key_claims
                kept.append(page)
        return kept

    async def _extract(
        self, pages: list[dict], topic: str
    ) -> tuple[list[KnowledgeNode], list[KnowledgeEdge]]:
        all_nodes: list[KnowledgeNode] = []
        all_edges: list[KnowledgeEdge] = []
        for page in pages:
            url = page["url"]
            await self.sources.register(url, title=page.get("title", ""), source_type="web")
            try:
                nodes, edges, _result = await self.extractor.extract(
                    page["text"], topic, source=url
                )
                all_nodes.extend(nodes)
                all_edges.extend(edges)
            except Exception as exc:  # noqa: BLE001 - skip a bad page, keep the job alive
                logger.warning("extraction failed for %s: %s", url, exc)
        return all_nodes, all_edges
