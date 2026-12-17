"""Atomic staging persistence for D4-A extracted facts, question candidates, and review items."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from rocket_ingestion.models.fact import ExtractedFact
from rocket_ingestion.models.normalized_record import NormalizedEntityRecord
from rocket_ingestion.models.question_candidate import (
    QuestionCandidate,
    QuestionReviewItem,
)
from rocket_ingestion.storage.raw_store import atomic_write_bytes, atomic_write_json


def load_normalized_entities(normalized_root: Path, run_id: str) -> list[NormalizedEntityRecord]:
    entities_dir = normalized_root / run_id / "entities"
    if not entities_dir.is_dir():
        raise FileNotFoundError(f"Normalized entities directory does not exist: {entities_dir}")
    entities: list[NormalizedEntityRecord] = []
    for path in sorted(entities_dir.glob("*.json")):
        raw = json.loads(path.read_text(encoding="utf-8"))
        entities.append(NormalizedEntityRecord.model_validate(raw))
    return entities


class QuestionStagingStore:
    """Persists D4-A staging artifacts under `staging/facts/`, `staging/questions/`, and `staging/review/`."""

    def __init__(
        self,
        *,
        facts_root: Path,
        questions_root: Path,
        review_root: Path,
        collection_run_id: str,
    ) -> None:
        self.collection_run_id = collection_run_id
        self.facts_dir = facts_root / collection_run_id
        self.facts_path = self.facts_dir / "facts.json"
        self.questions_dir = questions_root / collection_run_id
        self.candidates_dir = self.questions_dir / "candidates"
        self.questions_manifest_path = self.questions_dir / "manifest.json"
        self.question_review_path = review_root / collection_run_id / "question_review.jsonl"

    def write_facts(self, facts: list[ExtractedFact]) -> Path:
        self.facts_dir.mkdir(parents=True, exist_ok=True)
        atomic_write_json(self.facts_path, [f.model_dump(mode="json") for f in facts])
        return self.facts_path

    def load_facts(self) -> list[ExtractedFact]:
        if not self.facts_path.is_file():
            raise FileNotFoundError(f"Extracted facts file not found: {self.facts_path}")
        raw = json.loads(self.facts_path.read_text(encoding="utf-8"))
        return [ExtractedFact.model_validate(item) for item in raw]

    def write_candidates(self, candidates: list[QuestionCandidate]) -> Path:
        self.candidates_dir.mkdir(parents=True, exist_ok=True)
        for cand in candidates:
            atomic_write_json(
                self.candidates_dir / f"{cand.question_id}.json",
                cand.model_dump(mode="json"),
            )
        counts = {
            "total": len(candidates),
            "validated": sum(1 for c in candidates if c.validation_status == "validated"),
            "needs_review": sum(1 for c in candidates if c.validation_status == "needs_review"),
            "rejected": sum(1 for c in candidates if c.validation_status == "rejected"),
        }
        atomic_write_json(
            self.questions_manifest_path,
            {
                "collection_run_id": self.collection_run_id,
                "generated_at": datetime.now(UTC).isoformat(),
                "counts": counts,
            },
        )
        return self.questions_manifest_path

    def write_review_items(self, items: list[QuestionReviewItem]) -> Path:
        self.question_review_path.parent.mkdir(parents=True, exist_ok=True)
        ordered = sorted(items, key=lambda i: (i.category, i.question_id or "", i.review_id))
        lines = [json.dumps(i.model_dump(mode="json"), ensure_ascii=False) for i in ordered]
        payload = ("\n".join(lines) + ("\n" if lines else "")).encode("utf-8")
        atomic_write_bytes(self.question_review_path, payload)
        return self.question_review_path
