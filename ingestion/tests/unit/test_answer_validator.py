from __future__ import annotations

from datetime import UTC, datetime

from rocket_ingestion.models.evidence import EvidenceRecord
from rocket_ingestion.models.fact import ExtractedFact
from rocket_ingestion.models.normalized_record import NormalizedEntityRecord, SourceReference
from rocket_ingestion.models.question_candidate import CanonicalAnswer, QuestionCandidate
from rocket_ingestion.processors.answer_validator import validate_question_candidates


def _base_entity(license_id: str = "CC0-1.0", description: str | None = None) -> NormalizedEntityRecord:
    return NormalizedEntityRecord(
        entity_id="ent_val_0000000000",
        canonical_label="Japan",
        normalized_label="japan",
        locale="en",
        entity_type="country",
        description=description,
        external_ids={"wikidata_qid": "Q17"},
        properties={"capital": "Tokyo"},
        source_references=[
            SourceReference(
                source="wikidata",
                source_record_id="Q17",
                raw_record_id="raw_j",
                collection_run_id="run-v",
                source_version="wdqs-live",
                license_id=license_id,
                retrieved_at=datetime.now(UTC),
            )
        ],
        resolution_status="resolved",
        confidence=1.0,
    )


def _base_fact(license_id: str = "CC0-1.0") -> ExtractedFact:
    ev = EvidenceRecord(
        evidence_id="ev_12345678",
        source="wikidata",
        source_record_id="Q17",
        external_id="Q17",
        property_id="P36",
        supporting_value="Tokyo",
        collection_run_id="run-v",
        retrieved_at=datetime.now(UTC),
        license_id=license_id,
    )
    return ExtractedFact(
        fact_id="fact_12345678",
        subject_entity_id="ent_val_0000000000",
        subject_label="Japan",
        subject_type="country",
        predicate_id="P36",
        predicate_label="capital",
        object_value="Tokyo",
        source_record_id="Q17",
        collection_run_id="run-v",
        evidence=[ev],
        retrieved_at=datetime.now(UTC),
    )


def _cand(
    *,
    qid: str,
    text: str,
    answer: str,
    fact: ExtractedFact,
    entity: NormalizedEntityRecord,
) -> QuestionCandidate:
    return QuestionCandidate(
        question_id=qid,
        fact_id=fact.fact_id,
        question_text=text,
        locale="en",
        category="geography",
        subject_entity_id=entity.entity_id,
        canonical_answer=CanonicalAnswer(
            display_label=answer,
            normalized_label=answer.lower(),
            answer_type="entity",
            source_identifier="Q17",
            evidence_ids=[fact.evidence[0].evidence_id],
        ),
        evidence=fact.evidence,
        generation_method="deterministic_template",
        generation_version="1.0.0",
        template_id="tpl_test",
        source_references=entity.source_references,
        content_hash="a" * 64,
    )


def test_validator_passes_clean_candidate_and_flags_ambiguity_license_and_mapping() -> None:
    ent = _base_entity()
    fact = _base_fact()
    good = _cand(qid="q_good_001", text="What is the capital of Japan?", answer="Tokyo", fact=fact, entity=ent)
    temporal = _cand(qid="q_temp_002", text="What is the current capital of Japan?", answer="Tokyo", fact=fact, entity=ent)
    superlative = _cand(qid="q_sup_003", text="What is the largest country?", answer="Tokyo", fact=fact, entity=ent)
    bad_ans = _cand(qid="q_bad_004", text="What is the capital of Japan?", answer="Osaka", fact=fact, entity=ent)

    nc_ent = _base_entity(license_id="CC-BY-NC-4.0")
    nc_fact = _base_fact(license_id="CC-BY-NC-4.0")
    bad_lic = _cand(qid="q_lic_005", text="What is the capital of Japan?", answer="Tokyo", fact=nc_fact, entity=nc_ent)

    res, reviews = validate_question_candidates(
        collection_run_id="run-v",
        candidates=[good, temporal, superlative, bad_ans, bad_lic],
        facts_by_id={fact.fact_id: fact},
        entities_by_id={ent.entity_id: ent},
    )

    by_id = {c.question_id: c for c in res}
    assert by_id["q_good_001"].validation_status == "validated"
    assert by_id["q_good_001"].editorial_status == "pending_review"
    assert by_id["q_temp_002"].validation_status == "needs_review"
    assert by_id["q_sup_003"].validation_status == "needs_review"
    assert by_id["q_bad_004"].validation_status == "rejected"
    assert by_id["q_lic_005"].validation_status == "rejected"

    cats = {r.category for r in reviews}
    assert {"temporal_fact", "ambiguous_question", "invalid_answer_mapping", "licensing_issue"} <= cats
