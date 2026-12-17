"""Collection request, checkpoint, manifest, and run-result metadata models."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class LicenseMetadata(BaseModel):
    """Source license and attribution obligations preserved alongside raw snapshots."""

    model_config = ConfigDict(frozen=True)

    license_id: str
    license_name: str
    license_url: str
    attribution: str
    commercial_use_permitted: bool
    notice_text: str | None = None


class CollectionErrorRecord(BaseModel):
    """Structured error entry recorded in the manifest instead of silently dropping data."""

    model_config = ConfigDict(frozen=True)

    timestamp: datetime
    stage: str
    batch_index: int | None = None
    source_record_id: str | None = None
    error_type: str
    message: str


class BatchRecord(BaseModel):
    """Metadata for a single collected batch."""

    model_config = ConfigDict(frozen=True)

    batch_index: int
    record_count: int
    request_params: dict[str, Any] = Field(default_factory=dict)
    completed_at: datetime


class CheckpointState(BaseModel):
    """Resumable cursor state persisted atomically after each committed batch."""

    source: str
    collection_run_id: str
    cursor: dict[str, Any] = Field(default_factory=dict)
    batches_completed: int = 0
    records_collected: int = 0
    updated_at: datetime


class CollectionManifest(BaseModel):
    """Top-level manifest for an immutable collection run."""

    collection_run_id: str
    source: str
    source_version: str
    collector_version: str
    status: Literal["in_progress", "completed", "completed_with_errors", "failed", "dry_run"]
    started_at: datetime
    completed_at: datetime | None = None
    scope: dict[str, Any]
    record_count: int = 0
    duplicate_count: int = 0
    successful_batches: list[BatchRecord] = Field(default_factory=list)
    failed_batches: list[CollectionErrorRecord] = Field(default_factory=list)
    errors: list[CollectionErrorRecord] = Field(default_factory=list)
    license_metadata: LicenseMetadata
    checkpoint: CheckpointState | None = None


class CollectionRequest(BaseModel):
    """Input configuration passed to any `BaseCollector` implementation."""

    collection_run_id: str | None = None
    output_dir: Path = Field(default=Path("staging/raw"))
    scope: str = Field(default="countries")
    batch_size: int = Field(default=25, ge=1, le=500)
    max_records: int = Field(default=100, ge=1, le=100_000)
    timeout_seconds: float = Field(default=30.0, gt=0.0, le=120.0)
    max_retries: int = Field(default=4, ge=0, le=10)
    rate_limit_seconds: float = Field(default=1.0, ge=0.0, le=60.0)
    resume: bool = False
    dry_run: bool = False
    wordnet_path: Path | None = None
    custom_instance_of_qid: str | None = None


class CollectionRunResult(BaseModel):
    """Summary returned by `BaseCollector.collect()`."""

    collection_run_id: str
    source: str
    run_dir: Path
    manifest_path: Path | None
    record_count: int
    duplicate_count: int
    error_count: int
    status: str
