"""Manual rarity curation and immutable score-version management (D4-B)."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime

from rocket_ingestion.models.curation import (
    RarityAssignment,
    RarityAuditEntry,
    ScoreVersionRecord,
)
from rocket_ingestion.models.question_candidate import CanonicalAnswer, QuestionCandidate


def create_score_version(
    *,
    version_name: str,
    tier_config: dict[str, int] | None = None,
    description: str = "",
) -> ScoreVersionRecord:
    """Creates a new `draft` staging score version without inventing default tiers."""
    if not version_name.strip():
        raise ValueError("version_name must not be empty")
    now = datetime.now(UTC)
    sv_id = f"sv_{hashlib.sha256(f'{version_name}:{now.isoformat()}'.encode()).hexdigest()[:16]}"
    return ScoreVersionRecord(
        score_version_id=sv_id,
        version_name=version_name.strip(),
        scoring_method="manual_editorial",
        tier_config=dict(tier_config or {}),
        status="draft",
        description=description,
        created_at=now,
    )


def approve_score_version(
    *,
    score_version: ScoreVersionRecord,
    reviewer_id: str,
) -> ScoreVersionRecord:
    """Transitions a `draft` score version to `approved` (immutable)."""
    if score_version.status != "draft":
        raise ValueError(
            f"Only 'draft' score versions can be approved (current status: {score_version.status!r})"
        )
    if not score_version.tier_config:
        raise ValueError("Cannot approve a score version with an empty tier_config")
    return score_version.model_copy(
        update={
            "status": "approved",
            "approved_by": reviewer_id,
            "approved_at": datetime.now(UTC),
        }
    )


def assign_manual_rarity(
    *,
    question: QuestionCandidate,
    score_version: ScoreVersionRecord,
    tier_code: str | None,
    rationale: str,
    reviewer_id: str,
    existing: RarityAssignment | None = None,
) -> RarityAssignment:
    """
    Assigns a manual editorial rarity tier under a `draft` ScoreVersionRecord.
    - Refuses to mutate `approved` or `retired` score versions.
    - Marks assignment `unresolved` if `tier_config` or `tier_code` is missing/unconfigured
      instead of guessing points.
    """
    if score_version.status != "draft":
        raise ValueError(
            f"Score version {score_version.version_name!r} is {score_version.status!r} and immutable; "
            "create a new draft score version to modify rarity assignments."
        )
    if not rationale.strip():
        raise ValueError("Rarity assignment requires a non-empty rationale")

    now = datetime.now(UTC)
    assignment_id = (
        existing.assignment_id
        if existing
        else f"rar_{hashlib.sha256(f'{question.question_id}:{score_version.score_version_id}'.encode()).hexdigest()[:16]}"
    )

    if not score_version.tier_config or not tier_code or tier_code not in score_version.tier_config:
        entry = RarityAuditEntry(
            timestamp=now,
            actor=reviewer_id,
            action="marked_unresolved",
            tier_code=tier_code,
            points=None,
            rationale=rationale.strip(),
        )
        return RarityAssignment(
            assignment_id=assignment_id,
            question_id=question.question_id,
            canonical_answer_label=question.canonical_answer.display_label,
            score_version_id=score_version.score_version_id,
            score_version_name=score_version.version_name,
            tier_code=tier_code,
            points=None,
            rationale=rationale.strip(),
            status="unresolved",
            reviewer_id=reviewer_id,
            assigned_at=now,
            audit_history=[*(existing.audit_history if existing else []), entry],
        )

    points = score_version.tier_config[tier_code]
    entry = RarityAuditEntry(
        timestamp=now,
        actor=reviewer_id,
        action="assigned_tier",
        tier_code=tier_code,
        points=points,
        rationale=rationale.strip(),
    )
    return RarityAssignment(
        assignment_id=assignment_id,
        question_id=question.question_id,
        canonical_answer_label=question.canonical_answer.display_label,
        canonical_answer_key=question.canonical_answer.normalized_label,
        score_version_id=score_version.score_version_id,
        score_version_name=score_version.version_name,
        tier_code=tier_code,
        points=points,
        rationale=rationale.strip(),
        status="draft",
        reviewer_id=reviewer_id,
        assigned_at=now,
        audit_history=[*(existing.audit_history if existing else []), entry],
    )


def assign_answer_rarity(
    *,
    question_id: str,
    answer: CanonicalAnswer,
    score_version: ScoreVersionRecord,
    tier_code: str | None,
    rationale: str,
    reviewer_id: str,
    existing: RarityAssignment | None = None,
) -> RarityAssignment:
    """
    Assigns a manual editorial rarity tier to one specific `CanonicalAnswer` of a
    single- or multi-answer question under a `draft` ScoreVersionRecord.
    Rarity is independent of question difficulty and never guesses missing tiers.
    """
    if score_version.status != "draft":
        raise ValueError(
            f"Score version {score_version.version_name!r} is {score_version.status!r} and immutable; "
            "create a new draft score version to modify rarity assignments."
        )
    if not rationale.strip():
        raise ValueError("Rarity assignment requires a non-empty rationale")

    now = datetime.now(UTC)
    ans_key = answer.answer_id or answer.normalized_label
    assignment_id = (
        existing.assignment_id
        if existing
        else f"rar_{hashlib.sha256(f'{question_id}:{ans_key}:{score_version.score_version_id}'.encode()).hexdigest()[:16]}"
    )

    if not score_version.tier_config or not tier_code or tier_code not in score_version.tier_config:
        entry = RarityAuditEntry(
            timestamp=now,
            actor=reviewer_id,
            action="marked_unresolved",
            tier_code=tier_code,
            points=None,
            rationale=rationale.strip(),
        )
        return RarityAssignment(
            assignment_id=assignment_id,
            question_id=question_id,
            canonical_answer_label=answer.display_label,
            canonical_answer_key=answer.normalized_label,
            score_version_id=score_version.score_version_id,
            score_version_name=score_version.version_name,
            tier_code=tier_code,
            points=None,
            rationale=rationale.strip(),
            status="unresolved",
            reviewer_id=reviewer_id,
            assigned_at=now,
            audit_history=[*(existing.audit_history if existing else []), entry],
        )

    points = score_version.tier_config[tier_code]
    entry = RarityAuditEntry(
        timestamp=now,
        actor=reviewer_id,
        action="assigned_tier",
        tier_code=tier_code,
        points=points,
        rationale=rationale.strip(),
    )
    return RarityAssignment(
        assignment_id=assignment_id,
        question_id=question_id,
        canonical_answer_label=answer.display_label,
        canonical_answer_key=answer.normalized_label,
        score_version_id=score_version.score_version_id,
        score_version_name=score_version.version_name,
        tier_code=tier_code,
        points=points,
        rationale=rationale.strip(),
        status="draft",
        reviewer_id=reviewer_id,
        assigned_at=now,
        audit_history=[*(existing.audit_history if existing else []), entry],
    )
