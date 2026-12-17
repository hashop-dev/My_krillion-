"""Staging question candidate, canonical answer, and review models (D4-A)."""

from __future__ import annotations

import hashlib
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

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


def compute_multi_answer_content_hash(
    *,
    normalized_question: str,
    normalized_answers: list[str],
    locale: str,
    category: str,
) -> str:
    """
    Deterministic content hash for single- or multi-answer questions.
    For a single answer, produces the exact same SHA-256 as `compute_question_content_hash`.
    """
    unique_sorted = sorted({a for a in normalized_answers if a})
    if not unique_sorted:
        raise ValueError("At least one non-empty normalized answer is required")
    if len(unique_sorted) == 1:
        return compute_question_content_hash(
            normalized_question=normalized_question,
            normalized_answer=unique_sorted[0],
            locale=locale,
            category=category,
        )
    joined = "||".join(unique_sorted)
    raw = f"{locale}|{category}|{normalized_question}|{joined}"
    return hashlib.sha256(raw.encode()).hexdigest()


def compute_answer_id(source_identifier: str, normalized_label: str) -> str:
    raw = f"{source_identifier}:{normalized_label}"
    return f"ans_{hashlib.sha256(raw.encode()).hexdigest()[:16]}"


class CanonicalAnswer(BaseModel):
    """Canonical answer bound to a resolved entity or validated structured value."""

    answer_id: str | None = None
    entity_id: str | None = None
    display_label: str = Field(min_length=1)
    normalized_label: str = Field(min_length=1)
    answer_type: Literal["entity", "structured_value"] = "entity"
    source_identifier: str = Field(min_length=1)
    evidence_ids: list[str] = Field(min_length=1)
    source_references: list[SourceReference] = Field(default_factory=list)
    editorial_status: EditorialStatus = "pending_review"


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
    accepted_answers: list[CanonicalAnswer] = Field(default_factory=list)
    evidence: list[EvidenceRecord] = Field(min_length=1)
    generation_method: str
    generation_version: str
    template_id: str
    validation_status: QuestionValidationStatus = "needs_review"
    editorial_status: EditorialStatus = "pending_review"
    source_references: list[SourceReference] = Field(min_length=1)
    content_hash: str = Field(min_length=64, max_length=64)
    validation_reasons: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _sync_accepted_answers(self) -> QuestionCandidate:
        if not self.accepted_answers:
            self.accepted_answers = [self.canonical_answer]
        seen_norms: set[str] = set()
        for ans in self.accepted_answers:
            key = ans.normalized_label.strip().lower()
            if key in seen_norms:
                raise ValueError(
                    f"Duplicate canonical answer {ans.display_label!r} in question {self.question_id}"
                )
            seen_norms.add(key)
        return self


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
