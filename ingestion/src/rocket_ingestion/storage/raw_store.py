"""Atomic JSON and raw-record storage under `staging/raw/<source>/<run_id>/`."""

from __future__ import annotations

import json
import os
import uuid
from pathlib import Path
from typing import Any

from rocket_ingestion.models.source_record import RawSourceRecord


def atomic_write_bytes(target: Path, data: bytes) -> None:
    """Atomically writes bytes to `target` via a sibling temp file + fsync + replace."""
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.parent / f".{target.name}.tmp.{uuid.uuid4().hex}"
    try:
        with open(tmp_path, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, target)
    except Exception:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise


def atomic_write_json(target: Path, payload: Any) -> None:
    """Serializes `payload` as UTF-8 JSON and writes it atomically."""
    encoded = json.dumps(payload, ensure_ascii=False, indent=2, default=str).encode("utf-8")
    atomic_write_bytes(target, encoded)


class RawStore:
    """Manages immutable raw collection run directories and record persistence."""

    def __init__(self, output_dir: Path, source: str, collection_run_id: str) -> None:
        self.output_dir = output_dir
        self.source = source
        self.collection_run_id = collection_run_id
        self.run_dir = output_dir / source / collection_run_id
        self.records_dir = self.run_dir / "records"
        self.manifest_path = self.run_dir / "manifest.json"
        self.checkpoint_path = self.run_dir / "checkpoint.json"

    def initialize(self, *, resume: bool) -> None:
        """Prepares run directories, refusing to overwrite an existing run unless resuming."""
        if self.run_dir.exists() and not resume:
            raise FileExistsError(
                f"Collection run directory already exists: {self.run_dir}. "
                "Pass --resume or choose a new collection_run_id."
            )
        self.records_dir.mkdir(parents=True, exist_ok=True)

    def record_path(self, record_id: str) -> Path:
        return self.records_dir / f"{record_id}.json"

    def write_record(self, record: RawSourceRecord) -> bool:
        """
        Persists `record` atomically if not already present in this run.
        Returns True if newly written, False if skipped as an in-run duplicate.
        """
        target = self.record_path(record.record_id)
        if target.exists():
            return False
        atomic_write_json(target, record.model_dump(mode="json"))
        return True

    def list_record_ids(self) -> list[str]:
        if not self.records_dir.exists():
            return []
        return sorted(p.stem for p in self.records_dir.glob("*.json") if not p.name.startswith("."))
