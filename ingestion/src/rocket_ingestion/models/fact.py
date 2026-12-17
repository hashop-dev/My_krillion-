"""Extracted structured fact models (D4-A)."""

from __future__ import annotations

import hashlib
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from rocket_ingestion.models.evidence import EvidenceRecord


def compute_fact_id(
    subject_entity_id: str,
    predicate_id: str,
    object_value: str,
) -> str:
    raw = f"{subject_entity_id}:{predicate_id}:{object_value}"
    return f"fact_{hashlib.sha256(raw.encode()).hexdigest()[:16]}"


class ExtractedFact(BaseModel):
    """Structured factual relationship extracted from a resolved entity."""

    fact_id: str = Field(min_length=8)
    subject_entity_id: str
    subject_label: str
    subject_type: str
    predicate_id: str
    predicate_label: str
    object_value: str
    object_entity_id: str | None = None
    value_type: str = "string"
    qualifiers: dict[str, Any] = Field(default_factory=dict)
    source_record_id: str
    collection_run_id: str
    evidence: list[EvidenceRecord] = Field(min_length=1)
    retrieved_at: datetime
