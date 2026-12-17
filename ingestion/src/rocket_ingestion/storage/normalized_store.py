"""Deterministic atomic storage for D3 normalized entities and lexical records."""

from __future__ import annotations

from pathlib import Path

from rocket_ingestion.models.duplicate_result import DuplicateReport
from rocket_ingestion.models.normalized_record import (
    NormalizedEntityRecord,
    NormalizedLexicalRecord,
    NormalizedManifest,
)
from rocket_ingestion.storage.raw_store import atomic_write_json


class NormalizedStore:
    """Writes normalized D3 outputs under `staging/normalized/<collection_run_id>/`."""

    def __init__(self, normalized_root: Path, collection_run_id: str) -> None:
        self.run_dir = normalized_root / collection_run_id
        self.entities_dir = self.run_dir / "entities"
        self.lexical_dir = self.run_dir / "lexical_records"
        self.manifest_path = self.run_dir / "manifest.json"
        self.duplicates_path = self.run_dir / "duplicates.json"

    def initialize(self) -> None:
        self.entities_dir.mkdir(parents=True, exist_ok=True)
        self.lexical_dir.mkdir(parents=True, exist_ok=True)

    def write_entity(self, entity: NormalizedEntityRecord) -> Path:
        target = self.entities_dir / f"{entity.entity_id}.json"
        atomic_write_json(target, entity.model_dump(mode="json"))
        return target

    def write_lexical_record(self, record: NormalizedLexicalRecord) -> Path:
        target = self.lexical_dir / f"{record.record_id}.json"
        atomic_write_json(target, record.model_dump(mode="json"))
        return target

    def write_duplicates(self, report: DuplicateReport) -> Path:
        atomic_write_json(self.duplicates_path, report.model_dump(mode="json"))
        return self.duplicates_path

    def write_manifest(self, manifest: NormalizedManifest) -> Path:
        atomic_write_json(self.manifest_path, manifest.model_dump(mode="json"))
        return self.manifest_path
