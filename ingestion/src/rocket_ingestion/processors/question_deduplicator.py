"""Deterministic duplicate question detection for D4-A."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime

from rocket_ingestion.models.question_candidate import (
    QuestionCandidate,
    QuestionReviewItem,
)
from rocket_ingestion.processors.text_normalizer import normalize_comparison_key


def deduplicate_question_candidates(
    *,
    collection_run_id: str,
    candidates: list[QuestionCandidate],
) -> tuple[list[QuestionCandidate], list[QuestionReviewItem]]:
    """
    Detects exact duplicate question text, duplicate content hashes, and
    duplicate `(fact_id, template_id)` pairs while keeping distinct questions
    about the same entity intact.
    """
    now = datetime.now(UTC)
    seen_texts: dict[str, str] = {}
    seen_hashes: dict[str, str] = {}
    seen_fact_templates: dict[tuple[str, str], str] = {}

    kept: list[QuestionCandidate] = []
    review_items: list[QuestionReviewItem] = []

    for cand in candidates:
        norm_text = normalize_comparison_key(cand.question_text, cand.locale)
        ft_key = (cand.fact_id, cand.template_id)

        dup_reason: str | None = None
        if norm_text in seen_texts:
            dup_reason = f"Exact duplicate question text of {seen_texts[norm_text]}"
        elif cand.content_hash in seen_hashes:
            dup_reason = f"Duplicate content_hash of {seen_hashes[cand.content_hash]}"
        elif ft_key in seen_fact_templates:
            dup_reason = f"Duplicate (fact_id, template_id) of {seen_fact_templates[ft_key]}"

        if dup_reason is not None:
            rid = f"rev_{hashlib.sha256(f'{collection_run_id}:{cand.question_id}:dup'.encode()).hexdigest()[:16]}"
            review_items.append(
                QuestionReviewItem(
                    review_id=rid,
                    collection_run_id=collection_run_id,
                    category="duplicate_question",
                    fact_id=cand.fact_id,
                    question_id=cand.question_id,
                    message=dup_reason,
                    evidence_ids=[ev.evidence_id for ev in cand.evidence],
                    created_at=now,
                )
            )
            kept.append(
                cand.model_copy(
                    update={
                        "validation_status": "rejected",
                        "validation_reasons": [*cand.validation_reasons, f"duplicate_question: {dup_reason}"],
                    }
                )
            )
            continue

        seen_texts[norm_text] = cand.question_id
        seen_hashes[cand.content_hash] = cand.question_id
        seen_fact_templates[ft_key] = cand.question_id
        kept.append(cand)

    return kept, review_items
