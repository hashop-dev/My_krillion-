"""Difficulty classification, manual rarity curation, score versioning, and editorial review models (D4-B)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from rocket_ingestion.models.alias_candidate import AliasCandidate
from rocket_ingestion.models.evidence import EvidenceRecord
from rocket_ingestion.models.normalized_record import SourceReference
from rocket_ingestion.models.question_candidate import (
    CanonicalAnswer,
    EditorialStatus,
    QuestionValidationStatus,
)

DifficultyLevel = Literal["easy", "medium", "hard"]
ScoreVersionStatus = Literal["draft", "approved", "retired"]
RarityAssignmentStatus = Literal["unresolved", "draft", "approved"]
EditorialDecisionType = Literal["approve", "reject", "request_changes"]


class DifficultyClassification(BaseModel):
    """Explainable difficulty classification independent of answer rarity."""

    question_id: str
    difficulty: DifficultyLevel
    rationale: str
    classification_version: str
    is_editorial_override: bool = False
    reviewer_id: str | None = None
    classified_at: datetime


class ScoreVersionRecord(BaseModel):
    """Staging score version mirroring Rocket's immutable `score_versions` lifecycle."""

    score_version_id: str
    version_name: str
    scoring_method: Literal["manual_editorial"] = "manual_editorial"
    tier_config: dict[str, int] = Field(default_factory=dict)
    status: ScoreVersionStatus = "draft"
    description: str = ""
    created_at: datetime
    approved_by: str | None = None
    approved_at: datetime | None = None


class RarityAuditEntry(BaseModel):
    timestamp: datetime
    actor: str
    action: str
    tier_code: str | None = None
    points: int | None = None
    rationale: str


class RarityAssignment(BaseModel):
    """Manual editorial rarity assignment tied to a specific ScoreVersionRecord."""

    assignment_id: str
    question_id: str
    canonical_answer_label: str
    canonical_answer_key: str | None = None
    score_version_id: str
    score_version_name: str
    tier_code: str | None = None
    points: int | None = Field(default=None, ge=0)
    rationale: str
    status: RarityAssignmentStatus = "unresolved"
    source_kind: Literal["editorial"] = "editorial"
    reviewer_id: str | None = None
    assigned_at: datetime
    audit_history: list[RarityAuditEntry] = Field(default_factory=list)


class EditorialDecisionEntry(BaseModel):
    decision: EditorialDecisionType
    reviewer_id: str
    rationale: str
    decided_at: datetime


class AnswerReviewEntry(BaseModel):
    """Per-answer editorial review state, rarity assignment, and aliases for multi-answer questions."""

    answer: CanonicalAnswer
    editorial_status: EditorialStatus = "pending_review"
    rarity: RarityAssignment | None = None
    accepted_aliases: list[AliasCandidate] = Field(default_factory=list)
    rejected_aliases: list[AliasCandidate] = Field(default_factory=list)
    pending_aliases: list[AliasCandidate] = Field(default_factory=list)
    decision_history: list[EditorialDecisionEntry] = Field(default_factory=list)


class EditorialReviewBundle(BaseModel):
    """Complete machine-readable package for human editorial inspection and sign-off."""

    question_id: str
    question_text: str
    locale: str
    category: str
    canonical_answer: CanonicalAnswer
    answer_reviews: list[AnswerReviewEntry] = Field(default_factory=list)
    evidence: list[EvidenceRecord]
    accepted_aliases: list[AliasCandidate] = Field(default_factory=list)
    rejected_aliases: list[AliasCandidate] = Field(default_factory=list)
    pending_aliases: list[AliasCandidate] = Field(default_factory=list)
    difficulty: DifficultyClassification | None = None
    rarity: RarityAssignment | None = None
    source_references: list[SourceReference]
    validation_status: QuestionValidationStatus
    validation_reasons: list[str] = Field(default_factory=list)
    editorial_status: EditorialStatus = "pending_review"
    decision_history: list[EditorialDecisionEntry] = Field(default_factory=list)

    def effective_answer_reviews(self) -> list[AnswerReviewEntry]:
        """
        Returns per-answer review entries for multi-answer bundles, or synthesizes a
        backward-compatible single-answer entry from legacy fields when `answer_reviews` is empty.
        """
        if self.answer_reviews:
            return list(self.answer_reviews)
        return [
            AnswerReviewEntry(
                answer=self.canonical_answer,
                editorial_status=self.editorial_status,
                rarity=self.rarity,
                accepted_aliases=list(self.accepted_aliases),
                rejected_aliases=list(self.rejected_aliases),
                pending_aliases=list(self.pending_aliases),
                decision_history=list(self.decision_history),
            )
        ]


class ContentQualityReport(BaseModel):
    """Aggregate quality metrics and distribution flags for a staging run."""

    collection_run_id: str
    generated_at: datetime
    total_candidates: int = 0
    validated_candidates: int = 0
    awaiting_editorial_approval: int = 0
    rejected_candidates: int = 0
    missing_aliases_count: int = 0
    alias_candidates_awaiting_review: int = 0
    difficulty_distribution: dict[str, int] = Field(default_factory=dict)
    rarity_distribution: dict[str, int] = Field(default_factory=dict)
    duplicate_count: int = 0
    category_distribution: dict[str, int] = Field(default_factory=dict)
    source_distribution: dict[str, int] = Field(default_factory=dict)
    license_exclusions_count: int = 0
    warnings: list[str] = Field(default_factory=list)
    details: dict[str, Any] = Field(default_factory=dict)


class ReadinessBlocker(BaseModel):
    """Explicit reason why a question candidate is not yet publishable."""

    question_id: str
    blocker_code: str
    message: str


class ContentReadinessReport(BaseModel):
    """7-stage lifecycle & publishability readiness report for a staging run (D5-C1)."""

    collection_run_id: str
    generated_at: datetime
    import_verified: bool = False
    stage_counts: dict[str, int] = Field(default_factory=dict)
    staging_ready_question_ids: list[str] = Field(default_factory=list)
    publishable_question_ids: list[str] = Field(default_factory=list)
    blocked_question_ids: list[str] = Field(default_factory=list)
    blockers: list[ReadinessBlocker] = Field(default_factory=list)
    summary: str = ""


class ScoreVersionValidationIssue(BaseModel):
    code: str
    message: str


class ScoreVersionApprovalReport(BaseModel):
    """Auditable validation, approval, and optional DB activation report (D5-C2)."""

    score_version_id: str
    version_name: str
    staging_status: ScoreVersionStatus
    db_status: str | None = None
    valid: bool
    issues: list[ScoreVersionValidationIssue] = Field(default_factory=list)
    checked_questions_count: int = 0
    assigned_rarity_count: int = 0
    expected_content_hashes: list[str] = Field(default_factory=list)
    config_sha256: str = ""
    approved_by: str | None = None
    approved_at: datetime | None = None
    activated_at: datetime | None = None
    summary: str = ""
