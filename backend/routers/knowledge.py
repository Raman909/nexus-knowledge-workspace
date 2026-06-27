"""Read endpoints for the knowledge graph, memory, and response traces."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from dependencies import get_graph, get_memory, get_responses
from services.graph import GraphService
from services.memory import MemoryService
from services.responses import ResponseStore

router = APIRouter(tags=["knowledge"])


@router.get("/graph")
async def get_graph_full(graph: GraphService = Depends(get_graph)) -> dict:
    return graph.to_dict()


@router.get("/graph/contradictions")
async def get_contradictions(graph: GraphService = Depends(get_graph)) -> dict:
    return {"contradictions": graph.find_contradictions()}


@router.get("/graph/node/{node_id}")
async def get_node(node_id: str, graph: GraphService = Depends(get_graph)) -> dict:
    node = graph.get_node(node_id)
    if node is None:
        raise HTTPException(status_code=404, detail="Node not found")
    return {
        "node": node,
        "neighbors": graph.get_neighbors(node_id),
        "lineage": graph.get_lineage(node_id),
    }


@router.get("/memory")
async def get_memory_summary(memory: MemoryService = Depends(get_memory)) -> dict:
    return memory.summary()


@router.get("/knowledge/trace/{response_id}")
async def get_trace(
    response_id: str,
    responses: ResponseStore = Depends(get_responses),
    graph: GraphService = Depends(get_graph),
) -> dict:
    stored = responses.get(response_id)
    if stored is None:
        raise HTTPException(status_code=404, detail="Response not found")

    nodes_trace = []
    for nid in stored.get("node_ids", []):
        lineage = graph.get_lineage(nid)
        if lineage:
            nodes_trace.append(lineage)

    return {
        "response_id": response_id,
        "message": stored.get("message"),
        "response": stored.get("response_text"),
        "confidence": stored.get("confidence"),
        "sources": stored.get("source_urls", []),
        "contradictions": stored.get("contradictions", []),
        "knowledge_nodes": nodes_trace,
    }
