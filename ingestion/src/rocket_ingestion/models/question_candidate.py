"""Staging question candidate, canonical answer, and review models (D4-A)."""

from __future__ import annotations

import hashlib
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from rocket_ingestion.models.evidence import EvidenceRecord
from rocket_ingestion.models.normalized_record import SourceReference

QuestionValidationStatus = Literal["validated", "needs_review", "rejected"]
EditorialStatus = Literal["pending_review", "approved", "rejected"]
QuestionReviewCategory = Literal[
    "unsupported_fact",
    "ambiguous_question",
    "missing_evidence",
    "invalid_answer_mapping",
    "licensing_issue",
    "duplicate_question",
    "temporal_fact",
    "editorial_review_required",
]


def compute_question_content_hash(
    *,
    normalized_question: str,
    normalized_answer: str,
    locale: str,
    category: str,
) -> str:
    raw = f"{locale}|{category}|{normalized_question}|{normalized_answer}"
    return hashlib.sha256(raw.encode()).hexdigest()


class CanonicalAnswer(BaseModel):
    """Canonical answer bound to a resolved entity or validated structured value."""

    entity_id: str | None = None
    display_label: str = Field(min_length=1)
    normalized_label: str = Field(min_length=1)
    answer_type: Literal["entity", "structured_value"] = "entity"
    source_identifier: str = Field(min_length=1)
    evidence_ids: list[str] = Field(min_length=1)


class QuestionCandidate(BaseModel):
    """Staging-only question candidate (distinct from production `questions` schema)."""

    question_id: str = Field(min_length=8)
    fact_id: str = Field(min_length=8)
    question_text: str = Field(min_length=5)
    locale: str = "en"
    category: str
    difficulty_placeholder: int = Field(default=1, ge=1, le=5)
    subject_entity_id: str
    canonical_answer: CanonicalAnswer
    evidence: list[EvidenceRecord] = Field(min_length=1)
    generation_method: str
    generation_version: str
    template_id: str
    validation_status: QuestionValidationStatus = "needs_review"
    editorial_status: EditorialStatus = "pending_review"
    source_references: list[SourceReference] = Field(min_length=1)
    content_hash: str = Field(min_length=64, max_length=64)
    validation_reasons: list[str] = Field(default_factory=list)


class QuestionReviewItem(BaseModel):
    """Machine-readable review item explaining why a fact/question needs review or failed."""

    review_id: str
    collection_run_id: str
    category: QuestionReviewCategory
    fact_id: str | None = None
    question_id: str | None = None
    message: str
    evidence_ids: list[str] = Field(default_factory=list)
    details: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
