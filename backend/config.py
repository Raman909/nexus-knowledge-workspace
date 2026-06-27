"""Central configuration: storage paths and CORS origins.

``STORAGE_DIR`` can be overridden via env so Render can point it at a mounted
persistent disk; locally it defaults to ``backend/storage``.
"""

from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent

STORAGE_DIR = Path(os.getenv("STORAGE_DIR", str(BASE_DIR / "storage")))

GRAPH_PATH = STORAGE_DIR / "graph.json"
MEMORY_PATH = STORAGE_DIR / "memory.json"
SOURCES_PATH = STORAGE_DIR / "sources.json"
RESPONSES_PATH = STORAGE_DIR / "responses.json"
RESEARCH_PATH = STORAGE_DIR / "research_results.json"


def cors_origins() -> list[str]:
    raw = os.getenv("CORS_ORIGINS", "")
    origins = [o.strip() for o in raw.split(",") if o.strip()]
    # Always allow the local Vite dev server.
    defaults = ["http://localhost:5173", "http://127.0.0.1:5173"]
    for d in defaults:
        if d not in origins:
            origins.append(d)
    return origins
