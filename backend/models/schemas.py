"""Pydantic v2 models for the Intelligence Workspace.

Everything that crosses an API boundary or gets persisted to a JSON store is
defined here. Persisted models are serialized with ``model_dump(mode="json")``
so datetimes become ISO strings and the result is plain-JSON safe.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

# ----------------------------------------------------------------------------
# Shared helpers
# ----------------------------------------------------------------------------

NodeType = Literal[
    "entity",
    "fact",
    "decision",
    "insight",
    "question",
    "evidence",
    "contradiction",
]


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ----------------------------------------------------------------------------
# Core knowledge-graph models
# ----------------------------------------------------------------------------


class KnowledgeNode(BaseModel):
    id: str = Field(default_factory=_uuid)
    type: NodeType
    content: str
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    sources: list[str] = Field(default_factory=list)
    supporting_evidence: list[str] = Field(default_factory=list)
    contradicting_evidence: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=_now)
    updated_at: datetime = Field(default_factory=_now)
    deprecated: bool = False

    # Optional bookkeeping fields used by the pipeline (not in the original
    # spec but harmless extras that travel with the node).
    topics: list[str] = Field(default_factory=list)
    reference_count: int = 1
    deprecation_reason: Optional[str] = None
    potential_duplicate_of: Optional[str] = None


class KnowledgeEdge(BaseModel):
    source_id: str
    target_id: str
    relationship: str  # e.g. "supports", "contradicts", "relates_to", "depends_on"
    weight: float = 1.0


# ----------------------------------------------------------------------------
# Memory
# ----------------------------------------------------------------------------


class MemoryEntry(BaseModel):
    session_id: str
    topic: str
    summary: str
    key_learnings: list[str] = Field(default_factory=list)
    timestamp: datetime = Field(default_factory=_now)


class GlobalLearning(BaseModel):
    id: str = Field(default_factory=_uuid)
    content: str
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    topic: Optional[str] = None
    node_id: Optional[str] = None
    reference_count: int = 1
    reinforced: bool = False
    flagged_contradiction: bool = False
    created_at: datetime = Field(default_factory=_now)
    updated_at: datetime = Field(default_factory=_now)


# ----------------------------------------------------------------------------
# Request models
# ----------------------------------------------------------------------------


class ResearchRequest(BaseModel):
    topic: str


class ChatRequest(BaseModel):
    message: str
    session_id: str


class UploadRequest(BaseModel):
    """Used for the JSON (URL) variant of the upload endpoint."""

    file_type: Optional[str] = None
    content: Optional[str] = None
    url: Optional[str] = None


# ----------------------------------------------------------------------------
# Extraction (the structured-output target for the extractor LLM call)
# ----------------------------------------------------------------------------


class ExtractedEntity(BaseModel):
    name: str
    type: Optional[str] = None
    description: Optional[str] = ""
    confidence: float = Field(default=0.6, ge=0.0, le=1.0)


class ExtractedFact(BaseModel):
    claim: str
    confidence: float = Field(default=0.6, ge=0.0, le=1.0)
    evidence_quote: Optional[str] = ""


class ExtractedRelationship(BaseModel):
    from_: str = Field(alias="from")
    to: str
    relationship_type: str = "relates_to"
    description: Optional[str] = ""

    model_config = {"populate_by_name": True}


class ExtractedDecision(BaseModel):
    decision: str
    rationale: Optional[str] = ""
    confidence: float = Field(default=0.6, ge=0.0, le=1.0)


class ExtractedQuestion(BaseModel):
    question: str
    importance: Optional[str] = "medium"


class ExtractedInsight(BaseModel):
    insight: str
    type: Literal["obvious", "non_obvious"] = "non_obvious"
    confidence: float = Field(default=0.6, ge=0.0, le=1.0)


class NoiseElement(BaseModel):
    element: str
    reason_excluded: Optional[str] = ""


class ExtractionResult(BaseModel):
    entities: list[ExtractedEntity] = Field(default_factory=list)
    facts: list[ExtractedFact] = Field(default_factory=list)
    relationships: list[ExtractedRelationship] = Field(default_factory=list)
    decisions: list[ExtractedDecision] = Field(default_factory=list)
    questions: list[ExtractedQuestion] = Field(default_factory=list)
    insights: list[ExtractedInsight] = Field(default_factory=list)
    noise_elements: list[NoiseElement] = Field(default_factory=list)


class NoiseFilterResult(BaseModel):
    relevant: bool = True
    relevance_score: float = Field(default=0.5, ge=0.0, le=1.0)
    key_claims: list[str] = Field(default_factory=list)
    reason: Optional[str] = ""


# ----------------------------------------------------------------------------
# Research result + synthesis
# ----------------------------------------------------------------------------


class ConfidenceBreakdown(BaseModel):
    overall: float = 0.0
    by_type: dict[str, float] = Field(default_factory=dict)
    node_count: int = 0


class ResearchResult(BaseModel):
    job_id: Optional[str] = None
    topic: str
    executive_summary: str = ""
    key_entities: list[str] = Field(default_factory=list)
    key_facts: list[str] = Field(default_factory=list)
    open_questions: list[str] = Field(default_factory=list)
    insights: list[str] = Field(default_factory=list)
    confidence_breakdown: ConfidenceBreakdown = Field(default_factory=ConfidenceBreakdown)
    node_ids: list[str] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=_now)


# ----------------------------------------------------------------------------
# Async job tracking (research)
# ----------------------------------------------------------------------------

JobState = Literal["pending", "running", "completed", "failed"]


class JobStep(BaseModel):
    label: str
    state: Literal["pending", "running", "completed", "error"] = "pending"
    detail: Optional[str] = ""


class JobStatus(BaseModel):
    job_id: str
    topic: str
    state: JobState = "pending"
    step: str = ""
    progress: float = Field(default=0.0, ge=0.0, le=1.0)
    steps: list[JobStep] = Field(default_factory=list)
    result: Optional[ResearchResult] = None
    error: Optional[str] = None
    created_at: datetime = Field(default_factory=_now)
    updated_at: datetime = Field(default_factory=_now)


# ----------------------------------------------------------------------------
# Chat + trace
# ----------------------------------------------------------------------------


class Contradiction(BaseModel):
    node_a: str
    node_b: str
    description: Optional[str] = ""


class ChatResponse(BaseModel):
    response: str
    knowledge_used: list[str] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=list)
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    contradictions_found: list[Contradiction] = Field(default_factory=list)
    trace: dict[str, Any] = Field(default_factory=dict)
    response_id: Optional[str] = None


class StoredResponse(BaseModel):
    response_id: str = Field(default_factory=_uuid)
    session_id: str
    message: str
    response_text: str
    node_ids: list[str] = Field(default_factory=list)
    evidence_node_ids: list[str] = Field(default_factory=list)
    source_urls: list[str] = Field(default_factory=list)
    confidence: float = 0.0
    contradictions: list[Contradiction] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=_now)


# ----------------------------------------------------------------------------
# Upload result
# ----------------------------------------------------------------------------


class IgnoredContent(BaseModel):
    content: str
    reason: str = ""


class UploadResult(BaseModel):
    nodes_added: int = 0
    nodes_updated: int = 0
    nodes_deprecated: int = 0
    contradictions_detected: list[Contradiction] = Field(default_factory=list)
    ignored_content: list[IgnoredContent] = Field(default_factory=list)
    summary_of_learning: str = ""


# ----------------------------------------------------------------------------
# Health
# ----------------------------------------------------------------------------


class ProviderHealth(BaseModel):
    provider: str
    model: str
    status: str
    latency_ms: Optional[float] = None
    embed_model: Optional[str] = None
    detail: Optional[str] = None


class HealthResponse(BaseModel):
    status: str = "ok"
    llm: ProviderHealth
