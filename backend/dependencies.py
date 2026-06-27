"""FastAPI dependencies that expose the app-state singletons to routers."""

from __future__ import annotations

from fastapi import Request

from services.graph import GraphService
from services.jobs import JobRegistry
from services.llm_provider import LLMProvider
from services.memory import MemoryService
from services.research_store import ResearchStore
from services.responses import ResponseStore
from services.sources import SourceRegistry
from services.vector import VectorService


def get_llm(request: Request) -> LLMProvider:
    return request.app.state.llm


def get_graph(request: Request) -> GraphService:
    return request.app.state.graph


def get_vector(request: Request) -> VectorService:
    return request.app.state.vector


def get_memory(request: Request) -> MemoryService:
    return request.app.state.memory


def get_sources(request: Request) -> SourceRegistry:
    return request.app.state.sources


def get_responses(request: Request) -> ResponseStore:
    return request.app.state.responses


def get_research_store(request: Request) -> ResearchStore:
    return request.app.state.research_store


def get_jobs(request: Request) -> JobRegistry:
    return request.app.state.jobs


def get_researcher(request: Request):
    return request.app.state.researcher
