"""Answer alias candidate models and conservative classifications (D4-B)."""

from __future__ import annotations

import hashlib
from typing import Literal

from pydantic import BaseModel, Field

AliasClassification = Literal[
    "exact_equivalent",
    "abbreviation",
    "spelling_variant",
    "transliteration",
    "contextual_equivalent",
    "ambiguous",
    "related_but_not_equivalent",
    "invalid",
]

AliasReviewStatus = Literal["pending_review", "approved", "rejected"]


def compute_alias_id(question_id: str, normalized_alias: str) -> str:
    raw = f"{question_id}:{normalized_alias}"
    return f"alias_{hashlib.sha256(raw.encode()).hexdigest()[:16]}"


class AliasCandidate(BaseModel):
    """Staging answer alias candidate awaiting conservative editorial review."""

    alias_id: str = Field(min_length=8)
    question_id: str
    canonical_answer_id: str
    alias_text: str = Field(min_length=1)
    normalized_alias: str = Field(min_length=1, max_length=200)
    locale: str = "en"
    classification: AliasClassification
    source: str
    source_record_id: str
    evidence_ids: list[str] = Field(min_length=1)
    generation_method: str
    confidence: float = Field(ge=0.0, le=1.0)
    rationale: str
    review_status: AliasReviewStatus = "pending_review"
