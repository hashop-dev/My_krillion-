"""Entity resolution decision and human-review queue models."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

ResolutionStatus = Literal[
    "resolved",
    "unresolved",
    "ambiguous_needs_review",
    "invalid_source_record",
    "duplicate_source_record",
]


class CandidateMatch(BaseModel):
    """Candidate match surfaced during resolution (exact ID, exact label, or RapidFuzz)."""

    entity_id: str
    canonical_label: str
    entity_type: str
    locale: str
    match_method: Literal["external_id", "redirect", "exact_label", "rapidfuzz_candidate"]
    similarity_score: float = Field(ge=0.0, le=100.0)


class ResolutionDecision(BaseModel):
    """Auditable decision explaining how an EntityCandidate was resolved or flagged."""

    candidate_id: str
    source: str
    source_record_id: str
    status: ResolutionStatus
    resolved_entity_id: str | None = None
    confidence: float = Field(ge=0.0, le=1.0)
    reason: str
    supporting_evidence: list[str] = Field(default_factory=list)
    candidate_matches: list[CandidateMatch] = Field(default_factory=list)


class ReviewQueueItem(BaseModel):
    """Machine-readable review record written to `staging/review/<run_id>/`."""

    review_id: str
    collection_run_id: str
    classification: Literal[
        "unresolved",
        "ambiguous_needs_review",
        "invalid_source_record",
        "duplicate_source_record",
    ]
    source: str
    source_record_id: str
    raw_record_id: str | None = None
    issue_code: str
    message: str
    details: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
