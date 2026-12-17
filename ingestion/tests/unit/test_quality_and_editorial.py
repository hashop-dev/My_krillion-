from __future__ import annotations

from datetime import UTC, datetime

import pytest

from rocket_ingestion.models.evidence import EvidenceRecord
from rocket_ingestion.models.normalized_record import SourceReference
from rocket_ingestion.models.question_candidate import (
    CanonicalAnswer,
    QuestionCandidate,
    QuestionReviewItem,
)
from rocket_ingestion.processors.editorial_reviewer import (
    apply_editorial_decision,
    build_editorial_review_bundles,
)
from rocket_ingestion.processors.quality_reporter import build_quality_report


def _cand(qid: str, status: str = "validated") -> QuestionCandidate:
    now = datetime.now(UTC)
    ev = EvidenceRecord(
        evidence_id=f"ev_{qid}",
        source="wikidata",
        source_record_id="Q17",
        external_id="Q17",
        property_id="P36",
        supporting_value="Tokyo",
        collection_run_id="run-qe",
        retrieved_at=now,
        license_id="CC0-1.0",
    )
    ref = SourceReference(
        source="wikidata",
        source_record_id="Q17",
        raw_record_id="raw_j",
        collection_run_id="run-qe",
        source_version="wdqs-live",
        license_id="CC0-1.0",
        retrieved_at=now,
    )
    return QuestionCandidate(
        question_id=qid,
        fact_id=f"fact_{qid}",
        question_text="What is the capital of Japan?",
        locale="en",
        category="geography",
        subject_entity_id="ent_japan",
        canonical_answer=CanonicalAnswer(
            display_label="Tokyo",
            normalized_label="tokyo",
            answer_type="entity",
            source_identifier="Q17",
            evidence_ids=[ev.evidence_id],
        ),
        evidence=[ev],
        generation_method="deterministic_template",
        generation_version="1.0.0",
        template_id="tpl_1",
        validation_status=status,  # type: ignore[arg-type]
        source_references=[ref],
        content_hash="a" * 64,
    )


def test_editorial_decisions_and_quality_report() -> None:
    q1 = _cand("q_valid_1", "validated")
    q2 = _cand("q_rej_02", "rejected")

    bundles = build_editorial_review_bundles(
        candidates=[q1, q2],
        aliases=[],
        difficulties={},
        rarities={},
    )
    assert len(bundles) == 2

    approved = apply_editorial_decision(
        bundle=bundles[0],
        decision="approve",
        reviewer_id="ed-1",
        rationale="Verified accurate and clear",
    )
    assert approved.editorial_status == "approved"
    assert len(approved.decision_history) == 1

    req_changes = apply_editorial_decision(
        bundle=approved,
        decision="request_changes",
        reviewer_id="ed-2",
        rationale="Tighten phrasing",
    )
    assert req_changes.editorial_status == "pending_review"
    assert len(req_changes.decision_history) == 2

    with pytest.raises(ValueError, match="Cannot approve rejected"):
        apply_editorial_decision(
            bundle=bundles[1],
            decision="approve",
            reviewer_id="ed-1",
            rationale="Should fail",
        )

    report = build_quality_report(
        collection_run_id="run-qe",
        candidates=[q1, q2],
        aliases=[],
        difficulties={},
        rarities={},
        review_items=[
            QuestionReviewItem(
                review_id="rev_1",
                collection_run_id="run-qe",
                category="licensing_issue",
                question_id="q_rej_02",
                message="Excluded NC",
                created_at=datetime.now(UTC),
            )
        ],
    )
    assert report.total_candidates == 2
    assert report.validated_candidates == 1
    assert report.rejected_candidates == 1
    assert report.license_exclusions_count == 1
    assert len(report.warnings) == 1
