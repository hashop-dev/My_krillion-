"""Models for production database import mapping, unit reports, and batch manifests (D5-B)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

ImportUnitStatus = Literal[
    "imported",
    "skipped_duplicate",
    "rejected_unapproved",
    "rejected_incomplete",
    "rejected_conflict",
    "failed",
]


class MappedDataSource(BaseModel):
    name: str
    source_url: str
    dataset_version: str
    license_id: str
    attribution: str
    retrieved_at: datetime


class MappedEntity(BaseModel):
    entity_type: str
    canonical_label: str
    locale: str
    external_ids: dict[str, str] = Field(default_factory=dict)


class MappedAlias(BaseModel):
    alias_text: str
    normalized_alias: str
    locale: str
    alias_type: str


class MappedAnswerUnit(BaseModel):
    """One validated, editorially approved canonical answer with its own rarity and aliases."""

    entity: MappedEntity
    normalized_answer: str
    evidence: str
    aliases: list[MappedAlias] = Field(default_factory=list)
    tier_code: str
    points: int = Field(ge=0)
    rarity_rationale: str


class MappedProductionUnit(BaseModel):
    """Fully validated, schema-aligned unit ready for `rocket_importer` PostgreSQL insertion."""

    staging_question_id: str
    data_source: MappedDataSource
    entity: MappedEntity
    prompt: str
    category: str
    difficulty: int = Field(ge=1, le=5)
    locale: str
    content_hash: str = Field(min_length=64, max_length=64)
    evidence: str
    aliases: list[MappedAlias] = Field(default_factory=list)
    score_version_mode: Literal["unlimited", "daily"]
    score_version_number: int = Field(ge=1)
    tier_config: dict[str, int]
    tier_code: str
    points: int = Field(ge=0)
    rarity_rationale: str
    answers: list[MappedAnswerUnit] = Field(default_factory=list)


class ImportUnitReport(BaseModel):
    question_id: str
    status: ImportUnitStatus
    reason: str
    db_question_id: str | None = None
    db_entity_id: str | None = None
    db_mapping_id: str | None = None
    db_score_version_id: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)


class ImportManifest(BaseModel):
    import_batch_id: str
    collection_run_id: str
    dry_run: bool
    atomic_batch: bool
    started_at: datetime
    completed_at: datetime
    role_used: str
    score_version_name: str
    mode: Literal["unlimited", "daily"]
    total_bundles: int = 0
    imported_count: int = 0
    skipped_duplicate_count: int = 0
    rejected_count: int = 0
    failed_count: int = 0
    unit_reports: list[ImportUnitReport] = Field(default_factory=list)
