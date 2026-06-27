"""Knowledge-augmented chat endpoint."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends

from dependencies import get_graph, get_memory, get_responses, get_vector
from models.schemas import (
    ChatRequest,
    ChatResponse,
    Contradiction,
    StoredResponse,
)
from services.graph import GraphService
from services.llm_provider import get_llm_provider
from services.memory import MemoryService
from services.responses import ResponseStore
from services.vector import VectorService

logger = logging.getLogger("chat")

router = APIRouter(tags=["chat"])

_SYSTEM = (
    "You are a knowledge-augmented assistant. You have access to a structured "
    "knowledge base and memory from past research. Always ground your response in "
    "the provided knowledge. Always cite your sources using [Source: X] notation. "
    "Always indicate a confidence level. If you use knowledge from memory, say "
    "'Based on prior research...'. If contradictions exist, surface them explicitly."
)

_EMPTY_MESSAGE = (
    "No knowledge has been researched yet. Please run a research topic first using "
    "the Research panel."
)


@router.post("/chat", response_model=ChatResponse)
async def chat(
    req: ChatRequest,
    graph: GraphService = Depends(get_graph),
    vector: VectorService = Depends(get_vector),
    memory: MemoryService = Depends(get_memory),
    responses: ResponseStore = Depends(get_responses),
) -> ChatResponse:
    # Empty-knowledge guard: never call FAISS on an empty index; don't persist.
    if vector.is_empty():
        return ChatResponse(
            response=_EMPTY_MESSAGE,
            knowledge_used=[],
            sources=[],
            confidence=0.0,
            contradictions_found=[],
            response_id=None,
        )

    llm = get_llm_provider()

    # Retrieve relevant knowledge (FAISS) + memory.
    matches = await vector.search(req.message, k=5)
    used_nodes: list[dict] = []
    for nid, _score in matches:
        node = graph.get_node(nid)
        if node and not node.get("deprecated"):
            used_nodes.append(node)

    memory_context = memory.memory_context_for_chat(req.message)

    knowledge_block = _format_knowledge(used_nodes)
    used_ids = [n["id"] for n in used_nodes]
    sources = sorted({s for n in used_nodes for s in n.get("sources", [])})

    # Contradictions touching the used nodes.
    contradictions = [
        Contradiction(**c)
        for c in graph.find_contradictions()
        if c["node_a"] in used_ids or c["node_b"] in used_ids
    ]

    prompt = (
        f"Knowledge Context:\n{knowledge_block or '(none)'}\n\n"
        f"Memory Context:\n{memory_context or '(none)'}\n\n"
        f"User question: {req.message}\n\n"
        "Answer grounded in the knowledge above, cite sources as [Source: <url>], "
        "and state your confidence."
    )

    try:
        answer = await llm.complete(prompt, system=_SYSTEM)
    except Exception as exc:  # noqa: BLE001
        logger.warning("chat completion failed: %s", exc)
        answer = (
            "I couldn't reach the language model just now, but here is the most "
            "relevant knowledge I have:\n\n" + (knowledge_block or "(none)")
        )

    confidence = (
        round(sum(float(n.get("confidence", 0)) for n in used_nodes) / len(used_nodes), 3)
        if used_nodes
        else 0.0
    )

    # Evidence ids via lineage (for the trace).
    evidence_ids: list[str] = []
    for nid in used_ids:
        for ev in graph.get_lineage(nid).get("evidence", []):
            evidence_ids.append(ev["node_id"])

    stored = StoredResponse(
        session_id=req.session_id,
        message=req.message,
        response_text=answer,
        node_ids=used_ids,
        evidence_node_ids=list(dict.fromkeys(evidence_ids)),
        source_urls=sources,
        confidence=confidence,
        contradictions=contradictions,
    )
    await responses.add(stored)

    return ChatResponse(
        response=answer,
        knowledge_used=used_ids,
        sources=sources,
        confidence=confidence,
        contradictions_found=contradictions,
        trace={"node_ids": used_ids, "evidence_ids": stored.evidence_node_ids,
               "sources": sources},
        response_id=stored.response_id,
    )


def _format_knowledge(nodes: list[dict]) -> str:
    lines = []
    for n in nodes:
        srcs = ", ".join(n.get("sources", [])) or "no source"
        lines.append(
            f"- ({n.get('type')}, conf {n.get('confidence', 0):.2f}) "
            f"{n.get('content', '')} [Source: {srcs}]"
        )
    return "\n".join(lines)
