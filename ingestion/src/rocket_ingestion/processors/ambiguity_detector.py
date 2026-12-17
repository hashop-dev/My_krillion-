"""Deterministic ambiguity and temporal-fact detection for D4-A question candidates."""

from __future__ import annotations

import hashlib
import re
from collections import defaultdict
from datetime import UTC, datetime

from rocket_ingestion.models.fact import ExtractedFact
from rocket_ingestion.models.question_candidate import (
    QuestionCandidate,
    QuestionReviewCategory,
    QuestionReviewItem,
)

_TEMPORAL_RE = re.compile(r"\b(current|currently|present|today|now|incumbent)\b", re.IGNORECASE)
_UNQUALIFIED_SUPERLATIVE_RE = re.compile(
    r"\b(largest|smallest|biggest|tallest|longest|highest|lowest|oldest|youngest)\b",
    re.IGNORECASE,
)


def _review_id(run_id: str, qid: str, cat: str) -> str:
    return f"rev_{hashlib.sha256(f'{run_id}:{qid}:{cat}'.encode()).hexdigest()[:16]}"


def detect_ambiguities(
    *,
    collection_run_id: str,
    candidates: list[QuestionCandidate],
    facts_by_id: dict[str, ExtractedFact],
) -> dict[str, list[QuestionReviewItem]]:
    """
    Detects ambiguous, multi-answer, or time-dependent question candidates.
    Returns a mapping `question_id -> list[QuestionReviewItem]`.
    """
    now = datetime.now(UTC)
    issues: dict[str, list[QuestionReviewItem]] = defaultdict(list)

    # Group facts by (subject_entity_id, predicate_id) to detect multi-answer facts without qualifiers
    answers_per_subject_pred: dict[tuple[str, str], set[str]] = defaultdict(set)
    for item_fact in facts_by_id.values():
        answers_per_subject_pred[(item_fact.subject_entity_id, item_fact.predicate_id)].add(
            item_fact.object_value
        )

    for cand in candidates:
        fact = facts_by_id.get(cand.fact_id)
        if fact is None:
            issues[cand.question_id].append(
                QuestionReviewItem(
                    review_id=_review_id(collection_run_id, cand.question_id, "missing_evidence"),
                    collection_run_id=collection_run_id,
                    category="missing_evidence",
                    fact_id=cand.fact_id,
                    question_id=cand.question_id,
                    message="Question candidate references a missing ExtractedFact",
                    created_at=now,
                )
            )
            continue

        distinct_vals = answers_per_subject_pred[(fact.subject_entity_id, fact.predicate_id)]
        if len(distinct_vals) > 1 and not fact.qualifiers:
            issues[cand.question_id].append(
                QuestionReviewItem(
                    review_id=_review_id(collection_run_id, cand.question_id, "ambiguous_question"),
                    collection_run_id=collection_run_id,
                    category="ambiguous_question",
                    fact_id=fact.fact_id,
                    question_id=cand.question_id,
                    message=(
                        f"Multiple distinct values ({sorted(distinct_vals)}) exist for "
                        f"({fact.subject_label!r}, {fact.predicate_label!r}) without qualifier disambiguation"
                    ),
                    evidence_ids=[ev.evidence_id for ev in cand.evidence],
                    created_at=now,
                )
            )

        if _TEMPORAL_RE.search(cand.question_text) and "point_in_time" not in fact.qualifiers:
            issues[cand.question_id].append(
                QuestionReviewItem(
                    review_id=_review_id(collection_run_id, cand.question_id, "temporal_fact"),
                    collection_run_id=collection_run_id,
                    category="temporal_fact",
                    fact_id=fact.fact_id,
                    question_id=cand.question_id,
                    message="Time-dependent phrasing without a 'point_in_time' qualifier",
                    evidence_ids=[ev.evidence_id for ev in cand.evidence],
                    created_at=now,
                )
            )

        if _UNQUALIFIED_SUPERLATIVE_RE.search(cand.question_text) and "criterion" not in fact.qualifiers:
            cat: QuestionReviewCategory = "ambiguous_question"
            issues[cand.question_id].append(
                QuestionReviewItem(
                    review_id=_review_id(collection_run_id, cand.question_id, f"{cat}_sup"),
                    collection_run_id=collection_run_id,
                    category=cat,
                    fact_id=fact.fact_id,
                    question_id=cand.question_id,
                    message="Unqualified superlative requires an explicit measurement criterion",
                    evidence_ids=[ev.evidence_id for ev in cand.evidence],
                    created_at=now,
                )
            )

    return issues
