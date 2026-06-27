# Intelligence Workspace

Autonomous research + an evolving knowledge graph, with a grounded chat that cites
its sources and a force-graph visualization.

- **Autonomous research** — give it a topic; it searches the web (Tavily), fetches
  pages, filters noise, extracts structured knowledge, dedups it, and synthesizes.
- **Knowledge graph** — entities / facts / insights / contradictions with
  confidence + lineage, persisted as JSON (NetworkX).
- **Grounded chat** — answers cite `[Source: …]`, show confidence, and surface
  contradictions; every answer is traceable back to its sources.
- **Uploads** — PDF / DOCX / TXT / MD / URL are extracted into the same graph.
- **Dual LLM provider** — one gateway, switch HuggingFace ↔ Gemini with one env var.

## Architecture

```
backend/   FastAPI · NetworkX graph · FAISS (embeddings via the LLM gateway)
frontend/  React + Vite + Tailwind (dark) · react-force-graph-2d
```

The **only** module that talks to HuggingFace or Gemini is
`backend/services/llm_provider.py`. Everything else calls `get_llm_provider()`.

## Setup

### 1. Environment

Copy `.env.example` → `.env` (project root) and fill in keys:

```
LLM_PROVIDER=huggingface      # or "gemini"
HF_API_KEY=...                # needed when LLM_PROVIDER=huggingface
GEMINI_API_KEY=...            # needed when LLM_PROVIDER=gemini (and for HF fallback)
TAVILY_API_KEY=...            # needed for research
```

> If `LLM_PROVIDER=huggingface` and a generation call fails transiently (cold
> start / 503 / 429), the gateway automatically falls back to Gemini when a
> `GEMINI_API_KEY` is present.

### 2. Backend

Use **Python 3.11 or 3.12** (faiss-cpu wheels).

```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate   |   macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
uvicorn main:app --reload --port 8000        # single worker — required
```

> Run with a **single worker**. The FAISS index, job registry, and write lock are
> in-process; multiple workers would diverge.

Health check: <http://localhost:8000/health> → shows the active provider/model.

### 3. Frontend

```bash
cd frontend
npm install
npm run dev        # http://localhost:5173
```

`frontend/.env` → `VITE_API_URL=http://localhost:8000`.

## API

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/research` | start autonomous research (`{topic}` → `{job_id}`) |
| GET  | `/api/research/status?job_id=` | poll progress (defaults to latest job) |
| GET  | `/api/research/results?topic=` | persisted synthesis for a topic |
| POST | `/api/chat` | grounded answer (`{message, session_id}`) |
| POST | `/api/upload` | file (multipart) or `{url}` / `{content}` |
| GET  | `/api/graph` | full graph `{nodes, edges}` |
| GET  | `/api/graph/node/{id}` | node + neighbors + lineage |
| GET  | `/api/graph/contradictions` | contradiction pairs |
| GET  | `/api/memory` | memory summary |
| GET  | `/api/knowledge/trace/{response_id}` | full trace for a chat answer |
| GET  | `/health` | status + active provider |

## Deployment

- **Backend → Render**: `backend/render.yaml` (set `LLM_PROVIDER=gemini` + keys in
  the dashboard; mount a persistent disk at the storage dir).
- **Frontend → Vercel**: `frontend/vercel.json` (set Root Directory = `frontend`
  and `VITE_API_URL` to the Render URL).

## Notes / caveats

- HuggingFace free Inference API has cold starts; the first call may be slow or
  fall back to Gemini.
- Embeddings are network calls through the gateway; switching the embed provider
  changes the vector dimension — the FAISS index is rebuilt from the graph on
  every startup, so a provider switch is clean after a restart.
- Gemini free-tier RPM is low; a full research run (8–10 pages) can be slow.
