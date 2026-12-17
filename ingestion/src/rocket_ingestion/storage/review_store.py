"""Machine-readable review queue persistence under `staging/review/<collection_run_id>/`."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from rocket_ingestion.models.resolution_result import ReviewQueueItem
from rocket_ingestion.storage.raw_store import atomic_write_bytes, atomic_write_json


class ReviewStore:
    """Persists unresolved, ambiguous, and invalid review items as deterministic JSONL."""

    def __init__(self, review_root: Path, collection_run_id: str) -> None:
        self.collection_run_id = collection_run_id
        self.run_dir = review_root / collection_run_id
        self.unresolved_path = self.run_dir / "unresolved.jsonl"
        self.ambiguous_path = self.run_dir / "ambiguous.jsonl"
        self.invalid_path = self.run_dir / "invalid.jsonl"
        self.manifest_path = self.run_dir / "manifest.json"

    def write_all(self, items: list[ReviewQueueItem]) -> dict[str, int]:
        self.run_dir.mkdir(parents=True, exist_ok=True)

        unresolved = [i for i in items if i.classification == "unresolved"]
        ambiguous = [i for i in items if i.classification == "ambiguous_needs_review"]
        invalid = [
            i
            for i in items
            if i.classification in ("invalid_source_record", "duplicate_source_record")
        ]

        self._write_jsonl(self.unresolved_path, unresolved)
        self._write_jsonl(self.ambiguous_path, ambiguous)
        self._write_jsonl(self.invalid_path, invalid)

        counts = {
            "unresolved": len(unresolved),
            "ambiguous_needs_review": len(ambiguous),
            "invalid_or_duplicate": len(invalid),
            "total": len(items),
        }
        atomic_write_json(
            self.manifest_path,
            {
                "collection_run_id": self.collection_run_id,
                "generated_at": datetime.now(UTC).isoformat(),
                "counts": counts,
            },
        )
        return counts

    @staticmethod
    def _write_jsonl(path: Path, items: list[ReviewQueueItem]) -> None:
        ordered = sorted(items, key=lambda item: (item.source, item.source_record_id, item.issue_code))
        lines = [json.dumps(item.model_dump(mode="json"), ensure_ascii=False) for item in ordered]
        payload = ("\n".join(lines) + ("\n" if lines else "")).encode("utf-8")
        atomic_write_bytes(path, payload)
