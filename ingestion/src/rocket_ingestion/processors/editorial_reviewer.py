"""Machine-readable editorial review bundle builder and decision processor (D4-B)."""

from __future__ import annotations

from datetime import UTC, datetime

from rocket_ingestion.models.alias_candidate import AliasCandidate
from rocket_ingestion.models.curation import (
    AnswerReviewEntry,
    DifficultyClassification,
    EditorialDecisionEntry,
    EditorialDecisionType,
    EditorialReviewBundle,
    RarityAssignment,
)
from rocket_ingestion.models.question_candidate import (
    CanonicalAnswer,
    EditorialStatus,
    QuestionCandidate,
)
from rocket_ingestion.processors.answer_validator import APPROVED_LICENSES
from rocket_ingestion.processors.text_normalizer import (
    normalize_answer_alias_candidate,
    normalize_display_label,
)


def _alias_belongs_to_answer(alias: AliasCandidate, answer: CanonicalAnswer) -> bool:
    candidates = {
        answer.normalized_label.strip().lower(),
        answer.display_label.strip().lower(),
    }
    if answer.entity_id:
        candidates.add(answer.entity_id)
    if answer.answer_id:
        candidates.add(answer.answer_id)
    if answer.source_identifier:
        candidates.add(answer.source_identifier)
    return alias.canonical_answer_id in candidates or alias.canonical_answer_id.strip().lower() in candidates


def build_editorial_review_bundles(
    *,
    candidates: list[QuestionCandidate],
    aliases: list[AliasCandidate],
    difficulties: dict[str, DifficultyClassification],
    rarities: dict[str, RarityAssignment],
    answer_rarities: dict[tuple[str, str], RarityAssignment] | None = None,
    existing_bundles: dict[str, EditorialReviewBundle] | None = None,
) -> list[EditorialReviewBundle]:
    """Builds complete machine-readable bundles for human editorial inspection (single- or multi-answer)."""
    aliases_by_q: dict[str, list[AliasCandidate]] = {}
    for al in aliases:
        aliases_by_q.setdefault(al.question_id, []).append(al)

    ans_rarity_map = answer_rarities or {}
    bundles: list[EditorialReviewBundle] = []
    for cand in candidates:
        q_aliases = aliases_by_q.get(cand.question_id, [])
        accepted = [a for a in q_aliases if a.review_status == "approved"]
        rejected = [a for a in q_aliases if a.review_status == "rejected"]
        pending = [a for a in q_aliases if a.review_status == "pending_review"]

        prev = (existing_bundles or {}).get(cand.question_id)
        prev_ans_map: dict[str, AnswerReviewEntry] = {}
        if prev and prev.answer_reviews:
            prev_ans_map = {ar.answer.normalized_label: ar for ar in prev.answer_reviews}

        is_multi = len(cand.accepted_answers) > 1 or any(
            q_id == cand.question_id for q_id, _ in ans_rarity_map
        )
        answer_reviews: list[AnswerReviewEntry] = []
        if is_multi:
            for ans in cand.accepted_answers:
                ans_aliases = [a for a in q_aliases if _alias_belongs_to_answer(a, ans)]
                prev_ar = prev_ans_map.get(ans.normalized_label)
                ans_rarity = (
                    ans_rarity_map.get((cand.question_id, ans.normalized_label))
                    or (
                        rarities.get(cand.question_id)
                        if len(cand.accepted_answers) == 1
                        else None
                    )
                    or (prev_ar.rarity if prev_ar else None)
                )
                answer_reviews.append(
                    AnswerReviewEntry(
                        answer=ans,
                        editorial_status=prev_ar.editorial_status if prev_ar else ans.editorial_status,
                        rarity=ans_rarity,
                        accepted_aliases=[a for a in ans_aliases if a.review_status == "approved"],
                        rejected_aliases=[a for a in ans_aliases if a.review_status == "rejected"],
                        pending_aliases=[a for a in ans_aliases if a.review_status == "pending_review"],
                        decision_history=list(prev_ar.decision_history) if prev_ar else [],
                    )
                )

        primary_rarity = rarities.get(cand.question_id)
        if primary_rarity is None and answer_reviews:
            primary_rarity = answer_reviews[0].rarity

        bundles.append(
            EditorialReviewBundle(
                question_id=cand.question_id,
                question_text=cand.question_text,
                locale=cand.locale,
                category=cand.category,
                canonical_answer=cand.canonical_answer,
                answer_reviews=answer_reviews,
                evidence=cand.evidence,
                accepted_aliases=accepted,
                rejected_aliases=rejected,
                pending_aliases=pending,
                difficulty=difficulties.get(cand.question_id),
                rarity=primary_rarity,
                source_references=cand.source_references,
                validation_status=cand.validation_status,
                validation_reasons=cand.validation_reasons,
                editorial_status=prev.editorial_status if prev else cand.editorial_status,
                decision_history=list(prev.decision_history) if prev else [],
            )
        )
    return bundles


def apply_answer_editorial_decision(
    *,
    bundle: EditorialReviewBundle,
    answer_label: str,
    decision: EditorialDecisionType,
    reviewer_id: str,
    rationale: str,
) -> EditorialReviewBundle:
    """Explicitly approves, rejects, or requests changes on one individual answer in a bundle."""
    if not rationale.strip():
        raise ValueError("Answer editorial decision requires a non-empty rationale")
    if not reviewer_id.strip():
        raise ValueError("Answer editorial decision requires a non-empty reviewer_id")

    entries = bundle.effective_answer_reviews()
    target_key = answer_label.strip().lower()
    status_map: dict[EditorialDecisionType, EditorialStatus] = {
        "approve": "approved",
        "reject": "rejected",
        "request_changes": "pending_review",
    }
    entry = EditorialDecisionEntry(
        decision=decision,
        reviewer_id=reviewer_id.strip(),
        rationale=rationale.strip(),
        decided_at=datetime.now(UTC),
    )

    matched = False
    updated_entries: list[AnswerReviewEntry] = []
    for ar in entries:
        if (
            ar.answer.normalized_label.strip().lower() == target_key
            or ar.answer.display_label.strip().lower() == target_key
        ):
            matched = True
            updated_entries.append(
                ar.model_copy(
                    update={
                        "editorial_status": status_map[decision],
                        "answer": ar.answer.model_copy(
                            update={"editorial_status": status_map[decision]}
                        ),
                        "decision_history": [*ar.decision_history, entry],
                    }
                )
            )
        else:
            updated_entries.append(ar)

    if not matched:
        raise ValueError(
            f"Answer {answer_label!r} not found in editorial bundle {bundle.question_id}"
        )

    return bundle.model_copy(update={"answer_reviews": updated_entries})


def _validate_bundle_for_approval(bundle: EditorialReviewBundle) -> None:
    """Enforces strict approval guards for multi-answer editorial bundles."""
    if bundle.validation_status != "validated":
        raise ValueError(
            f"Cannot approve question {bundle.question_id}: validation_status is {bundle.validation_status!r}"
        )
    try:
        prompt = normalize_display_label(bundle.question_text)
    except ValueError as exc:
        raise ValueError(f"Cannot approve question {bundle.question_id}: invalid prompt ({exc})") from exc
    if len(prompt) < 5:
        raise ValueError(f"Cannot approve question {bundle.question_id}: prompt is too short")

    if not bundle.evidence or not bundle.source_references:
        raise ValueError(
            f"Cannot approve question {bundle.question_id}: missing evidence or source_references"
        )
    evidence_ids = {ev.evidence_id for ev in bundle.evidence}
    bad_licenses = [ev.license_id for ev in bundle.evidence if ev.license_id not in APPROVED_LICENSES]
    if bad_licenses:
        raise ValueError(
            f"Cannot approve question {bundle.question_id}: unapproved license(s) {sorted(set(bad_licenses))}"
        )

    approved_answers = [ar for ar in bundle.answer_reviews if ar.editorial_status == "approved"]
    pending_answers = [ar for ar in bundle.answer_reviews if ar.editorial_status == "pending_review"]
    if pending_answers:
        raise ValueError(
            f"Cannot approve question {bundle.question_id}: {len(pending_answers)} answer(s) still pending editorial review"
        )
    if not approved_answers:
        raise ValueError(
            f"Cannot approve question {bundle.question_id}: at least one answer must be explicitly approved"
        )

    seen_norms: set[str] = set()
    for ar in approved_answers:
        try:
            norm = normalize_answer_alias_candidate(ar.answer.display_label, locale=bundle.locale)
        except ValueError as exc:
            raise ValueError(
                f"Cannot approve question {bundle.question_id}: invalid answer {ar.answer.display_label!r} ({exc})"
            ) from exc
        if norm in seen_norms:
            raise ValueError(
                f"Cannot approve question {bundle.question_id}: duplicate approved answer {ar.answer.display_label!r}"
            )
        seen_norms.add(norm)
        missing_ev = [eid for eid in ar.answer.evidence_ids if eid not in evidence_ids]
        if missing_ev:
            raise ValueError(
                f"Cannot approve question {bundle.question_id}: answer {ar.answer.display_label!r} references unknown evidence {missing_ev}"
            )
        if (
            ar.rarity is None
            or ar.rarity.status == "unresolved"
            or not ar.rarity.tier_code
            or ar.rarity.points is None
        ):
            raise ValueError(
                f"Cannot approve question {bundle.question_id}: answer {ar.answer.display_label!r} is missing a resolved rarity assignment"
            )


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
    if decision == "approve" and bundle.answer_reviews:
        _validate_bundle_for_approval(bundle)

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
