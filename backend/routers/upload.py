"""Upload handler: ingest a file or URL into the knowledge base.

Accepts either multipart/form-data (field ``file``) or JSON ({"url": ...} or
{"file_type": ..., "content": ...}) on the same endpoint.
"""

from __future__ import annotations

import io
import logging
import uuid

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request

from dependencies import get_graph, get_memory, get_sources, get_vector
from models.schemas import IgnoredContent, UploadResult
from services.extractor import Extractor
from services.fetcher import clean_html, word_count
from services.graph import GraphService
from services.ingest import ingest
from services.llm_provider import get_llm_provider
from services.memory import MemoryService
from services.sources import SourceRegistry
from services.vector import VectorService

logger = logging.getLogger("upload")

router = APIRouter(tags=["upload"])

_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)


@router.post("/upload", response_model=UploadResult)
async def upload(
    request: Request,
    graph: GraphService = Depends(get_graph),
    vector: VectorService = Depends(get_vector),
    memory: MemoryService = Depends(get_memory),
    sources: SourceRegistry = Depends(get_sources),
) -> UploadResult:
    ctype = request.headers.get("content-type", "")
    text = ""
    source = ""
    source_type = "file"

    if "multipart/form-data" in ctype:
        form = await request.form()
        upload_file = form.get("file")
        if upload_file is None:
            raise HTTPException(status_code=400, detail="No file provided")
        raw = await upload_file.read()
        source = upload_file.filename or f"upload-{uuid.uuid4().hex[:8]}"
        text = _extract_file_text(source, raw)
    else:
        try:
            body = await request.json()
        except Exception:  # noqa: BLE001
            raise HTTPException(status_code=400, detail="Expected a file or JSON body")
        url = (body.get("url") or "").strip()
        if url:
            source = url
            source_type = "web"
            text = await _fetch_url_text(url)
        elif body.get("content"):
            text = body["content"]
            source = body.get("file_type") or f"pasted-{uuid.uuid4().hex[:8]}"
            source_type = "text"
        else:
            raise HTTPException(status_code=400, detail="Provide a file, url, or content")

    if word_count(text) < 20:
        return UploadResult(
            summary_of_learning="Nothing learned: the document had too little text.",
            ignored_content=[IgnoredContent(content=text[:200], reason="too short")],
        )

    await sources.register(source, title=source, source_type=source_type)

    llm = get_llm_provider()
    extractor = Extractor(llm)
    topic = source
    try:
        nodes, edges, extraction = await extractor.extract(text, topic, source=source)
    except Exception as exc:  # noqa: BLE001
        logger.warning("extraction failed for upload %s: %s", source, exc)
        raise HTTPException(status_code=502, detail=f"Extraction failed: {exc}")

    stats = await ingest(graph, vector, nodes, edges)

    # Persist what was learned into memory.
    key_learnings = [n.content for n in nodes if n.type in ("fact", "insight")][:10]
    await memory.save_session(
        session_id=f"upload-{uuid.uuid4().hex[:8]}",
        topic=topic,
        summary=f"Uploaded {source}: {stats['added']} new, {stats['updated']} reinforced.",
        key_learnings=key_learnings,
        node_ids=stats["all_node_ids"],
    )

    ignored = [
        IgnoredContent(content=ne.element, reason=ne.reason_excluded or "")
        for ne in extraction.noise_elements
    ]

    summary = (
        f"From '{source}': added {stats['added']} new knowledge items, "
        f"reinforced {stats['updated']}, detected {len(stats['contradictions'])} "
        f"contradiction(s)."
    )

    return UploadResult(
        nodes_added=stats["added"],
        nodes_updated=stats["updated"],
        nodes_deprecated=stats["deprecated"],
        contradictions_detected=stats["contradictions"],
        ignored_content=ignored,
        summary_of_learning=summary,
    )


# ---------------------------------------------------------------------------
# Text extraction helpers
# ---------------------------------------------------------------------------


def _extract_file_text(filename: str, raw: bytes) -> str:
    name = (filename or "").lower()
    if name.endswith(".pdf"):
        return _pdf_text(raw)
    if name.endswith(".docx"):
        return _docx_text(raw)
    if name.endswith((".txt", ".md", ".markdown", ".text")):
        return raw.decode("utf-8", errors="ignore")
    # Fallback: try utf-8 decode.
    return raw.decode("utf-8", errors="ignore")


def _pdf_text(raw: bytes) -> str:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(raw))
    return "\n".join((page.extract_text() or "") for page in reader.pages)


def _docx_text(raw: bytes) -> str:
    import docx  # python-docx

    doc = docx.Document(io.BytesIO(raw))
    return "\n".join(p.text for p in doc.paragraphs)


async def _fetch_url_text(url: str) -> str:
    async with httpx.AsyncClient() as client:
        resp = await client.get(url, headers={"User-Agent": _UA}, follow_redirects=True,
                                timeout=20.0)
        resp.raise_for_status()
        text, _title = clean_html(resp.text)
        return text
