"""Normalized intermediate record contracts (post-D3, pre-question-generation)."""

from __future__ import annotations

import hashlib
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


def compute_deterministic_entity_id(
    *,
    locale: str,
    entity_type: str,
    normalized_label: str,
    external_ids: dict[str, str],
) -> str:
    """Computes a deterministic 32-char hex identifier for a canonical entity."""
    if "wikidata_qid" in external_ids:
        anchor = f"wikidata:{external_ids['wikidata_qid']}"
    elif "gbif_taxon_key" in external_ids:
        anchor = f"gbif:{external_ids['gbif_taxon_key']}"
    else:
        anchor = f"label:{locale}:{entity_type}:{normalized_label}"
    return hashlib.sha256(anchor.encode()).hexdigest()[:32]


class SourceReference(BaseModel):
    """Preserves full provenance back to an immutable D2 raw snapshot."""

    model_config = ConfigDict(frozen=True)

    source: str
    source_record_id: str
    raw_record_id: str
    collection_run_id: str
    source_version: str
    license_id: str
    source_uri: str | None = None
    retrieved_at: datetime


class NormalizedEntityRecord(BaseModel):
    """Canonical entity representation produced by D3 normalization and resolution."""

    entity_id: str = Field(min_length=16, max_length=64)
    canonical_label: str = Field(min_length=1)
    normalized_label: str = Field(min_length=1)
    locale: str = Field(min_length=2)
    entity_type: str = Field(min_length=1)
    description: str | None = None
    external_ids: dict[str, str] = Field(default_factory=dict)
    alternative_labels: list[str] = Field(default_factory=list)
    properties: dict[str, Any] = Field(default_factory=dict)
    source_references: list[SourceReference] = Field(min_length=1)
    resolution_status: Literal[
        "resolved",
        "unresolved",
        "ambiguous_needs_review",
        "invalid_source_record",
        "duplicate_source_record",
    ]
    confidence: float = Field(ge=0.0, le=1.0)
    provenance_notes: list[str] = Field(default_factory=list)


class NormalizedLexicalRecord(BaseModel):
    """
    Normalized Princeton WordNet lexical synset record.
    Explicitly retains `lexical_record` classification and is NEVER auto-promoted
    to a Rocket entity or accepted answer alias.
    """

    record_id: str = Field(min_length=16, max_length=64)
    synset_offset: str = Field(pattern=r"^[0-9]{8}$")
    part_of_speech: Literal["n", "v", "a", "s", "r"]
    lemmas: list[str] = Field(min_length=1)
    normalized_lemmas: list[str] = Field(min_length=1)
    gloss: str
    relations: list[dict[str, str]] = Field(default_factory=list)
    locale: str = "en"
    source_version: str
    record_classification: Literal["raw_lexical_record"] = "raw_lexical_record"
    source_references: list[SourceReference] = Field(min_length=1)


class NormalizedManifest(BaseModel):
    """Manifest describing a deterministic D3 normalized output run."""

    collection_run_id: str
    processed_at: datetime
    processing_version: str
    sources_processed: list[str]
    entity_count: int = 0
    lexical_record_count: int = 0
    duplicate_count: int = 0
    review_counts: dict[str, int] = Field(default_factory=dict)
