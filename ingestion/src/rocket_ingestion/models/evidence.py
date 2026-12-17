"""Structured evidence provenance models for D4-A fact extraction and validation."""

from __future__ import annotations

import hashlib
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


def compute_evidence_id(
    source: str,
    source_record_id: str,
    property_id: str,
    supporting_value: str,
) -> str:
    raw = f"{source}:{source_record_id}:{property_id}:{supporting_value}"
    return f"ev_{hashlib.sha256(raw.encode()).hexdigest()[:16]}"


class EvidenceRecord(BaseModel):
    """Immutable evidence record linking a fact/question to an approved raw source."""

    model_config = ConfigDict(frozen=True)

    evidence_id: str = Field(min_length=8)
    source: str = Field(min_length=1)
    source_record_id: str = Field(min_length=1)
    external_id: str = Field(min_length=1)
    property_id: str = Field(min_length=1)
    supporting_value: str = Field(min_length=1)
    source_uri: str | None = None
    collection_run_id: str = Field(min_length=1)
    retrieved_at: datetime
    license_id: str = Field(min_length=1)
