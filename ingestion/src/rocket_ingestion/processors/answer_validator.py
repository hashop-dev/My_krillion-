"""Deterministic 8-rule answer and provenance validation for D4-A question candidates."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime

from rocket_ingestion.models.fact import ExtractedFact
from rocket_ingestion.models.normalized_record import NormalizedEntityRecord
from rocket_ingestion.models.question_candidate import (
    QuestionCandidate,
    QuestionReviewCategory,
    QuestionReviewItem,
)
from rocket_ingestion.processors.ambiguity_detector import detect_ambiguities
from rocket_ingestion.processors.text_normalizer import normalize_comparison_key

APPROVED_LICENSES = {"CC0-1.0", "CC-BY-4.0", "Princeton-WordNet-3.1"}


def _make_review(
    *,
    run_id: str,
    cand: QuestionCandidate,
    category: QuestionReviewCategory,
    message: str,
) -> QuestionReviewItem:
    rid = f"rev_{hashlib.sha256(f'{run_id}:{cand.question_id}:{category}:{message}'.encode()).hexdigest()[:16]}"
    return QuestionReviewItem(
        review_id=rid,
        collection_run_id=run_id,
        category=category,
        fact_id=cand.fact_id,
        question_id=cand.question_id,
        message=message,
        evidence_ids=[ev.evidence_id for ev in cand.evidence],
        created_at=datetime.now(UTC),
    )


def validate_question_candidates(
    *,
    collection_run_id: str,
    candidates: list[QuestionCandidate],
    facts_by_id: dict[str, ExtractedFact],
    entities_by_id: dict[str, NormalizedEntityRecord],
) -> tuple[list[QuestionCandidate], list[QuestionReviewItem]]:
    """
    Validates each `QuestionCandidate` against deterministic factual, structural,
    licensing, originality, and ambiguity rules. Never auto-approves `editorial_status`.
    """
    ambiguity_map = detect_ambiguities(
        collection_run_id=collection_run_id,
        candidates=candidates,
        facts_by_id=facts_by_id,
    )

    validated: list[QuestionCandidate] = []
    review_items: list[QuestionReviewItem] = []

    for cand in candidates:
        reasons: list[str] = []
        cand_reviews: list[QuestionReviewItem] = list(ambiguity_map.get(cand.question_id, []))
        rejected = False

        # 1 & 2. Canonical answer and supporting evidence exist
        if not cand.canonical_answer.display_label.strip():
            rejected = True
            cand_reviews.append(
                _make_review(
                    run_id=collection_run_id,
                    cand=cand,
                    category="invalid_answer_mapping",
                    message="Canonical answer display_label is empty",
                )
            )

        if not cand.evidence:
            rejected = True
            cand_reviews.append(
                _make_review(
                    run_id=collection_run_id,
                    cand=cand,
                    category="missing_evidence",
                    message="Question candidate has zero supporting evidence records",
                )
            )

        # 3 & 4. Evidence supports canonical answer & subject/answer mapping
        fact = facts_by_id.get(cand.fact_id)
        subject_entity = entities_by_id.get(cand.subject_entity_id)
        if subject_entity is None:
            rejected = True
            cand_reviews.append(
                _make_review(
                    run_id=collection_run_id,
                    cand=cand,
                    category="invalid_answer_mapping",
                    message=f"Subject entity {cand.subject_entity_id} not found",
                )
            )
        elif fact is not None:
            norm_ans = normalize_comparison_key(cand.canonical_answer.display_label, cand.locale)
            norm_obj = normalize_comparison_key(fact.object_value, cand.locale)
            norm_subj = normalize_comparison_key(subject_entity.canonical_label, cand.locale)
            if norm_ans not in (norm_obj, norm_subj):
                rejected = True
                cand_reviews.append(
                    _make_review(
                        run_id=collection_run_id,
                        cand=cand,
                        category="invalid_answer_mapping",
                        message="Canonical answer is not supported by fact subject or object value",
                    )
                )

        # 7. Licensing eligibility
        bad_licenses = [ev.license_id for ev in cand.evidence if ev.license_id not in APPROVED_LICENSES]
        if bad_licenses:
            rejected = True
            cand_reviews.append(
                _make_review(
                    run_id=collection_run_id,
                    cand=cand,
                    category="licensing_issue",
                    message=f"Unapproved or non-commercial source license(s): {sorted(set(bad_licenses))}",
                )
            )

        # 8. Originality check against source description text
        if subject_entity and subject_entity.description:
            norm_desc = normalize_comparison_key(subject_entity.description, cand.locale)
            norm_q = normalize_comparison_key(cand.question_text, cand.locale)
            if len(norm_desc) >= 20 and norm_desc in norm_q:
                cand_reviews.append(
                    _make_review(
                        run_id=collection_run_id,
                        cand=cand,
                        category="editorial_review_required",
                        message="Question wording closely overlaps source description text",
                    )
                )

        for item in cand_reviews:
            reasons.append(f"{item.category}: {item.message}")
            review_items.append(item)

        if rejected:
            status = "rejected"
        elif cand_reviews:
            status = "needs_review"
        else:
            status = "validated"

        updated = cand.model_copy(
            update={
                "validation_status": status,
                "editorial_status": "pending_review",
                "validation_reasons": reasons,
            }
        )
        validated.append(updated)

    return validated, review_items
