from __future__ import annotations

from datetime import UTC, datetime

from rocket_ingestion.models.evidence import EvidenceRecord
from rocket_ingestion.models.normalized_record import SourceReference
from rocket_ingestion.models.question_candidate import CanonicalAnswer, QuestionCandidate
from rocket_ingestion.processors.question_deduplicator import deduplicate_question_candidates


def test_duplicate_question_detection_preserves_distinct_questions_on_same_entity() -> None:
    now = datetime.now(UTC)
    ev = EvidenceRecord(
        evidence_id="ev_12345678",
        source="wikidata",
        source_record_id="Q17",
        external_id="Q17",
        property_id="P36",
        supporting_value="Tokyo",
        collection_run_id="run-dup",
        retrieved_at=now,
        license_id="CC0-1.0",
    )
    ref = SourceReference(
        source="wikidata",
        source_record_id="Q17",
        raw_record_id="raw_j",
        collection_run_id="run-dup",
        source_version="wdqs-live",
        license_id="CC0-1.0",
        retrieved_at=now,
    )

    def make_q(qid: str, fact_id: str, text: str, chash: str, tpl: str) -> QuestionCandidate:
        return QuestionCandidate(
            question_id=qid,
            fact_id=fact_id,
            question_text=text,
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
            template_id=tpl,
            validation_status="validated",
            source_references=[ref],
            content_hash=chash,
        )

    q1 = make_q("q_00000001", "fact_00001", "What is the capital of Japan?", "a" * 64, "tpl_1")
    q2_dup = make_q("q_00000002", "fact_00001", "  what is the capital of japan? ", "b" * 64, "tpl_2")
    q3_distinct = make_q("q_00000003", "fact_00002", "What is the ISO 3166-1 code for Japan?", "c" * 64, "tpl_3")

    kept, reviews = deduplicate_question_candidates(
        collection_run_id="run-dup",
        candidates=[q1, q2_dup, q3_distinct],
    )

    by_id = {c.question_id: c for c in kept}
    assert by_id["q_00000001"].validation_status == "validated"
    assert by_id["q_00000002"].validation_status == "rejected"
    assert by_id["q_00000003"].validation_status == "validated"
    assert len(reviews) == 1
    assert reviews[0].category == "duplicate_question"
