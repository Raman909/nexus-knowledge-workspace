"""Intelligence Workspace — FastAPI application entrypoint.

Run locally (single worker — in-memory FAISS / JobRegistry / lock require it)::

    cd backend
    uvicorn main:app --reload --port 8000
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv

# Load env BEFORE importing modules that read os.getenv at import/instantiation.
_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(_ROOT / ".env")
load_dotenv(Path(__file__).resolve().parent / ".env")  # also honor backend/.env

from fastapi import Depends, FastAPI  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402

from config import (  # noqa: E402
    GRAPH_PATH,
    MEMORY_PATH,
    RESEARCH_PATH,
    RESPONSES_PATH,
    SOURCES_PATH,
    cors_origins,
)
from dependencies import get_llm  # noqa: E402
from models.schemas import HealthResponse, ProviderHealth  # noqa: E402
from routers import chat, knowledge, research, upload  # noqa: E402
from services.graph import GraphService  # noqa: E402
from services.jobs import JobRegistry  # noqa: E402
from services.llm_provider import init_llm_provider  # noqa: E402
from services.memory import MemoryService  # noqa: E402
from services.research_store import ResearchStore  # noqa: E402
from services.researcher import Researcher  # noqa: E402
from services.responses import ResponseStore  # noqa: E402
from services.sources import SourceRegistry  # noqa: E402
from services.vector import VectorService  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("main")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # 1. LLM gateway (validates LLM_PROVIDER config; raises a clear error if bad).
    llm = init_llm_provider()
    logger.info("LLM provider=%s model=%s embed=%s", llm.provider, llm.active_model,
                llm.active_embed_model)

    # 2. Stores.
    graph = GraphService(GRAPH_PATH)
    graph.load()
    memory = MemoryService(MEMORY_PATH, llm)
    memory.load()
    sources = SourceRegistry(SOURCES_PATH)
    sources.load()
    responses = ResponseStore(RESPONSES_PATH)
    responses.load()
    research_store = ResearchStore(RESEARCH_PATH)
    research_store.load()
    jobs = JobRegistry()

    # 3. Vector index — rebuilt from the graph (single source of truth) using the
    #    active embed provider. Resilient: a provider hiccup won't block boot.
    vector = VectorService(llm)
    await vector.rebuild_from_graph(graph.get_all_nodes())

    # 4. Pipeline orchestrator.
    researcher = Researcher(
        graph=graph,
        vector=vector,
        memory=memory,
        sources=sources,
        jobs=jobs,
        research_store=research_store,
        llm=llm,
    )

    app.state.llm = llm
    app.state.graph = graph
    app.state.vector = vector
    app.state.memory = memory
    app.state.sources = sources
    app.state.responses = responses
    app.state.research_store = research_store
    app.state.jobs = jobs
    app.state.researcher = researcher

    logger.info(
        "Startup complete: %d nodes, %d edges, index_empty=%s",
        len(graph.get_all_nodes()),
        len(graph.get_all_edges()),
        vector.is_empty(),
    )
    try:
        yield
    finally:
        await llm.aclose()
        logger.info("Shutdown complete.")


app = FastAPI(title="Intelligence Workspace API", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins(),
    # Allow any localhost port in dev, and any *.vercel.app deployment in prod.
    allow_origin_regex=r"https?://(localhost|127\.0\.0\.1)(:\d+)?|https://([a-z0-9-]+\.)*vercel\.app",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],  # required so multipart upload preflight succeeds
)

app.include_router(research.router, prefix="/api")
app.include_router(chat.router, prefix="/api")
app.include_router(knowledge.router, prefix="/api")
app.include_router(upload.router, prefix="/api")


@app.get("/health", response_model=HealthResponse)
async def health(llm=Depends(get_llm)) -> HealthResponse:
    h = await llm.health_check()
    return HealthResponse(status="ok", llm=ProviderHealth(**h))
