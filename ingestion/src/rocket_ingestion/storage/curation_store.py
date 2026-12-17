"""Atomic staging persistence for D4-B aliases, difficulty, rarity, score versions, and editorial review."""

from __future__ import annotations

import json
from pathlib import Path

from rocket_ingestion.models.alias_candidate import AliasCandidate
from rocket_ingestion.models.curation import (
    ContentQualityReport,
    DifficultyClassification,
    EditorialReviewBundle,
    RarityAssignment,
    ScoreVersionRecord,
)
from rocket_ingestion.models.question_candidate import (
    QuestionCandidate,
    QuestionReviewItem,
)
from rocket_ingestion.storage.raw_store import atomic_write_json


class CurationStagingStore:
    """Manages D4-B staging artifacts under `staging/curation/<run_id>/` and `staging/score_versions/`."""

    def __init__(
        self,
        *,
        questions_root: Path,
        curation_root: Path,
        score_versions_root: Path,
        review_root: Path,
        collection_run_id: str,
    ) -> None:
        self.collection_run_id = collection_run_id
        self.candidates_dir = questions_root / collection_run_id / "candidates"
        self.curation_dir = curation_root / collection_run_id
        self.aliases_path = self.curation_dir / "alias_candidates.json"
        self.difficulty_path = self.curation_dir / "difficulty.json"
        self.rarity_path = self.curation_dir / "rarity_assignments.json"
        self.quality_report_path = self.curation_dir / "quality_report.json"
        self.editorial_review_path = self.curation_dir / "editorial_review_bundles.json"
        self.question_review_path = review_root / collection_run_id / "question_review.jsonl"
        self.score_versions_root = score_versions_root

    def load_candidates(self) -> list[QuestionCandidate]:
        if not self.candidates_dir.is_dir():
            raise FileNotFoundError(f"Question candidates directory not found: {self.candidates_dir}")
        return [
            QuestionCandidate.model_validate(json.loads(p.read_text(encoding="utf-8")))
            for p in sorted(self.candidates_dir.glob("*.json"))
        ]

    def load_question_reviews(self) -> list[QuestionReviewItem]:
        if not self.question_review_path.is_file():
            return []
        lines = self.question_review_path.read_text(encoding="utf-8").splitlines()
        return [QuestionReviewItem.model_validate(json.loads(line)) for line in lines if line.strip()]

    def write_aliases(self, aliases: list[AliasCandidate]) -> Path:
        self.curation_dir.mkdir(parents=True, exist_ok=True)
        atomic_write_json(self.aliases_path, [a.model_dump(mode="json") for a in aliases])
        return self.aliases_path

    def load_aliases(self) -> list[AliasCandidate]:
        if not self.aliases_path.is_file():
            return []
        raw = json.loads(self.aliases_path.read_text(encoding="utf-8"))
        return [AliasCandidate.model_validate(item) for item in raw]

    def write_difficulties(self, items: list[DifficultyClassification]) -> Path:
        self.curation_dir.mkdir(parents=True, exist_ok=True)
        atomic_write_json(self.difficulty_path, [d.model_dump(mode="json") for d in items])
        return self.difficulty_path

    def load_difficulties(self) -> dict[str, DifficultyClassification]:
        if not self.difficulty_path.is_file():
            return {}
        raw = json.loads(self.difficulty_path.read_text(encoding="utf-8"))
        parsed = [DifficultyClassification.model_validate(item) for item in raw]
        return {d.question_id: d for d in parsed}

    def save_score_version(self, sv: ScoreVersionRecord) -> Path:
        self.score_versions_root.mkdir(parents=True, exist_ok=True)
        target = self.score_versions_root / f"{sv.version_name}.json"
        atomic_write_json(target, sv.model_dump(mode="json"))
        return target

    def load_score_version(self, version_name: str) -> ScoreVersionRecord:
        target = self.score_versions_root / f"{version_name}.json"
        if not target.is_file():
            raise FileNotFoundError(f"Score version {version_name!r} not found at {target}")
        return ScoreVersionRecord.model_validate(json.loads(target.read_text(encoding="utf-8")))

    def write_rarities(self, items: list[RarityAssignment]) -> Path:
        self.curation_dir.mkdir(parents=True, exist_ok=True)
        atomic_write_json(self.rarity_path, [r.model_dump(mode="json") for r in items])
        return self.rarity_path

    def load_rarities(self) -> dict[str, RarityAssignment]:
        if not self.rarity_path.is_file():
            return {}
        raw = json.loads(self.rarity_path.read_text(encoding="utf-8"))
        parsed = [RarityAssignment.model_validate(item) for item in raw]
        return {r.question_id: r for r in parsed}

    def write_quality_report(self, report: ContentQualityReport) -> Path:
        self.curation_dir.mkdir(parents=True, exist_ok=True)
        atomic_write_json(self.quality_report_path, report.model_dump(mode="json"))
        return self.quality_report_path

    def write_editorial_bundles(self, bundles: list[EditorialReviewBundle]) -> Path:
        self.curation_dir.mkdir(parents=True, exist_ok=True)
        atomic_write_json(
            self.editorial_review_path, [b.model_dump(mode="json") for b in bundles]
        )
        return self.editorial_review_path

    def load_editorial_bundles(self) -> dict[str, EditorialReviewBundle]:
        if not self.editorial_review_path.is_file():
            return {}
        raw = json.loads(self.editorial_review_path.read_text(encoding="utf-8"))
        parsed = [EditorialReviewBundle.model_validate(item) for item in raw]
        return {b.question_id: b for b in parsed}
