"""Machine-readable editorial review bundle builder and decision processor (D4-B)."""

from __future__ import annotations

from datetime import UTC, datetime

from rocket_ingestion.models.alias_candidate import AliasCandidate
from rocket_ingestion.models.curation import (
    DifficultyClassification,
    EditorialDecisionEntry,
    EditorialDecisionType,
    EditorialReviewBundle,
    RarityAssignment,
)
from rocket_ingestion.models.question_candidate import EditorialStatus, QuestionCandidate


def build_editorial_review_bundles(
    *,
    candidates: list[QuestionCandidate],
    aliases: list[AliasCandidate],
    difficulties: dict[str, DifficultyClassification],
    rarities: dict[str, RarityAssignment],
    existing_bundles: dict[str, EditorialReviewBundle] | None = None,
) -> list[EditorialReviewBundle]:
    """Builds complete machine-readable bundles for human editorial inspection."""
    aliases_by_q: dict[str, list[AliasCandidate]] = {}
    for al in aliases:
        aliases_by_q.setdefault(al.question_id, []).append(al)

    bundles: list[EditorialReviewBundle] = []
    for cand in candidates:
        q_aliases = aliases_by_q.get(cand.question_id, [])
        accepted = [a for a in q_aliases if a.review_status == "approved"]
        rejected = [a for a in q_aliases if a.review_status == "rejected"]
        pending = [a for a in q_aliases if a.review_status == "pending_review"]

        prev = (existing_bundles or {}).get(cand.question_id)
        bundles.append(
            EditorialReviewBundle(
                question_id=cand.question_id,
                question_text=cand.question_text,
                locale=cand.locale,
                category=cand.category,
                canonical_answer=cand.canonical_answer,
                evidence=cand.evidence,
                accepted_aliases=accepted,
                rejected_aliases=rejected,
                pending_aliases=pending,
                difficulty=difficulties.get(cand.question_id),
                rarity=rarities.get(cand.question_id),
                source_references=cand.source_references,
                validation_status=cand.validation_status,
                validation_reasons=cand.validation_reasons,
                editorial_status=prev.editorial_status if prev else cand.editorial_status,
                decision_history=list(prev.decision_history) if prev else [],
            )
        )
    return bundles


def apply_editorial_decision(
    *,
    bundle: EditorialReviewBundle,
    decision: EditorialDecisionType,
    reviewer_id: str,
    rationale: str,
) -> EditorialReviewBundle:
    """Applies an explicit `approve | reject | request_changes` decision with audit history."""
    if not rationale.strip():
        raise ValueError("Editorial decision requires a non-empty rationale")
    if decision == "approve" and bundle.validation_status == "rejected":
        raise ValueError(
            f"Cannot approve rejected question candidate {bundle.question_id}"
        )

    status_map: dict[EditorialDecisionType, EditorialStatus] = {
        "approve": "approved",
        "reject": "rejected",
        "request_changes": "pending_review",
    }
    entry = EditorialDecisionEntry(
        decision=decision,
        reviewer_id=reviewer_id,
        rationale=rationale.strip(),
        decided_at=datetime.now(UTC),
    )
    return bundle.model_copy(
        update={
            "editorial_status": status_map[decision],
            "decision_history": [*bundle.decision_history, entry],
        }
    )
