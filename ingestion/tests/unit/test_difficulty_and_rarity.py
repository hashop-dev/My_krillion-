from __future__ import annotations

from datetime import UTC, datetime

import pytest

from rocket_ingestion.models.evidence import EvidenceRecord
from rocket_ingestion.models.fact import ExtractedFact
from rocket_ingestion.models.normalized_record import SourceReference
from rocket_ingestion.models.question_candidate import CanonicalAnswer, QuestionCandidate
from rocket_ingestion.processors.difficulty_classifier import (
    apply_difficulty_override,
    classify_question_difficulty,
)
from rocket_ingestion.processors.rarity_curator import (
    approve_score_version,
    assign_manual_rarity,
    create_score_version,
)


def _sample_q_and_fact(predicate_id: str = "P36") -> tuple[QuestionCandidate, ExtractedFact]:
    now = datetime.now(UTC)
    ev = EvidenceRecord(
        evidence_id="ev_12345678",
        source="wikidata",
        source_record_id="Q17",
        external_id="Q17",
        property_id=predicate_id,
        supporting_value="Tokyo",
        collection_run_id="run-dr",
        retrieved_at=now,
        license_id="CC0-1.0",
    )
    ref = SourceReference(
        source="wikidata",
        source_record_id="Q17",
        raw_record_id="raw_j",
        collection_run_id="run-dr",
        source_version="wdqs-live",
        license_id="CC0-1.0",
        retrieved_at=now,
    )
    fact = ExtractedFact(
        fact_id="fact_12345678",
        subject_entity_id="ent_japan",
        subject_label="Japan",
        subject_type="country",
        predicate_id=predicate_id,
        predicate_label="capital",
        object_value="Tokyo",
        source_record_id="Q17",
        collection_run_id="run-dr",
        evidence=[ev],
        retrieved_at=now,
    )
    q = QuestionCandidate(
        question_id="q_12345678",
        fact_id=fact.fact_id,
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
        validation_status="validated",
        source_references=[ref],
        content_hash="a" * 64,
    )
    return q, fact


def test_difficulty_classification_and_editorial_override() -> None:
    q_easy, f_easy = _sample_q_and_fact("P36")
    d_easy = classify_question_difficulty(question=q_easy, fact=f_easy)
    assert d_easy.difficulty == "easy"
    assert d_easy.is_editorial_override is False

    q_hard, f_hard = _sample_q_and_fact("P1086")
    d_hard = classify_question_difficulty(question=q_hard, fact=f_hard)
    assert d_hard.difficulty == "hard"

    overridden = apply_difficulty_override(
        existing=d_easy,
        difficulty="medium",
        rationale="Editorial calibration",
        reviewer_id="ed-1",
    )
    assert overridden.difficulty == "medium"
    assert overridden.is_editorial_override is True
    assert overridden.reviewer_id == "ed-1"


def test_rarity_curation_and_immutable_approved_score_version() -> None:
    q, _ = _sample_q_and_fact("P36")

    # Empty/missing tier_config marks assignment unresolved instead of guessing
    sv_empty = create_score_version(version_name="v0-empty")
    unresolved = assign_manual_rarity(
        question=q,
        score_version=sv_empty,
        tier_code="RARE",
        rationale="No config yet",
        reviewer_id="ed-1",
    )
    assert unresolved.status == "unresolved"
    assert unresolved.points is None

    # Configured draft score version assigns points and records audit trail
    sv_v1 = create_score_version(
        version_name="v1",
        tier_config={"COMMON": 10, "RARE": 60},
        description="Initial editorial curve",
    )
    assigned = assign_manual_rarity(
        question=q,
        score_version=sv_v1,
        tier_code="COMMON",
        rationale="Well-known capital city",
        reviewer_id="ed-1",
    )
    assert assigned.status == "draft"
    assert assigned.points == 10
    assert len(assigned.audit_history) == 1

    # Approved score version is immutable
    sv_approved = approve_score_version(score_version=sv_v1, reviewer_id="lead-1")
    assert sv_approved.status == "approved"
    with pytest.raises(ValueError, match="immutable"):
        assign_manual_rarity(
            question=q,
            score_version=sv_approved,
            tier_code="RARE",
            rationale="Attempted mutation",
            reviewer_id="ed-2",
        )

    # New draft version allows re-scoring
    sv_v2 = create_score_version(version_name="v2", tier_config={"COMMON": 10, "RARE": 60})
    reassigned = assign_manual_rarity(
        question=q,
        score_version=sv_v2,
        tier_code="RARE",
        rationale="Recalibrated in v2",
        reviewer_id="ed-2",
        existing=assigned,
    )
    assert reassigned.points == 60
    assert len(reassigned.audit_history) == 2
