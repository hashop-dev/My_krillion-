"""Manifest and checkpoint persistence helpers."""

from __future__ import annotations

import json
from pathlib import Path

from rocket_ingestion.models.collection_metadata import CheckpointState, CollectionManifest
from rocket_ingestion.storage.raw_store import atomic_write_json


def save_manifest(path: Path, manifest: CollectionManifest) -> None:
    """Persists `manifest` atomically."""
    atomic_write_json(path, manifest.model_dump(mode="json"))


def load_manifest(path: Path) -> CollectionManifest:
    """Loads and validates `CollectionManifest` from disk."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    return CollectionManifest.model_validate(raw)


def save_checkpoint(path: Path, checkpoint: CheckpointState) -> None:
    """Persists `checkpoint` atomically."""
    atomic_write_json(path, checkpoint.model_dump(mode="json"))


def load_checkpoint(path: Path) -> CheckpointState | None:
    """Loads `CheckpointState` if present, otherwise returns None."""
    if not path.exists():
        return None
    raw = json.loads(path.read_text(encoding="utf-8"))
    return CheckpointState.model_validate(raw)
