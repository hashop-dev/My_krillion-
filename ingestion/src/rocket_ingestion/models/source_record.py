"""Immutable raw source-record contracts (strictly pre-normalization / pre-editorial)."""

from __future__ import annotations

import hashlib
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


def compute_deterministic_record_id(source: str, source_record_id: str) -> str:
    """Computes a deterministic 32-char hex identifier from (source, source_record_id)."""
    digest = hashlib.sha256(f"{source}:{source_record_id}".encode()).hexdigest()
    return digest[:32]


class RawSourceRecord(BaseModel):
    """Base immutable raw record stored under `staging/raw/<source>/<run_id>/records/`."""

    model_config = ConfigDict(frozen=True)

    record_id: str = Field(min_length=16, max_length=64)
    source: str = Field(min_length=1)
    source_record_id: str = Field(min_length=1)
    source_version: str = Field(min_length=1)
    collection_run_id: str = Field(min_length=1)
    retrieved_at: datetime
    license_id: str = Field(min_length=1)
    raw_payload: dict[str, Any]
    request_metadata: dict[str, Any] = Field(default_factory=dict)


class RawWikidataRecord(RawSourceRecord):
    """Structured Wikidata entity snapshot collected from WDQS / Wikimedia APIs."""

    source: Literal["wikidata"] = "wikidata"
    qid: str = Field(pattern=r"^Q[1-9][0-9]*$")
    label_en: str = Field(min_length=1)
    description_en: str | None = None
    entity_type: str | None = None
    external_ids: dict[str, str] = Field(default_factory=dict)
    properties: dict[str, Any] = Field(default_factory=dict)
    source_uri: str = Field(min_length=1)


class WordNetRelation(BaseModel):
    """Raw lexical or semantic pointer between WordNet synsets."""

    model_config = ConfigDict(frozen=True)

    pointer_symbol: str
    target_offset: str
    target_pos: str
    source_target_indices: str


class RawLexicalRecord(RawSourceRecord):
    """Raw Princeton WordNet synset snapshot (NOT an approved Rocket answer alias)."""

    source: Literal["wordnet"] = "wordnet"
    synset_offset: str = Field(pattern=r"^[0-9]{8}$")
    part_of_speech: Literal["n", "v", "a", "s", "r"]
    lemmas: list[str] = Field(min_length=1)
    gloss: str
    relations: list[WordNetRelation] = Field(default_factory=list)
    record_classification: Literal["raw_lexical_record"] = "raw_lexical_record"
