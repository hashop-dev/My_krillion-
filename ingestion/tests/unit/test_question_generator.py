from __future__ import annotations

from datetime import UTC, datetime

from rocket_ingestion.models.normalized_record import NormalizedEntityRecord, SourceReference
from rocket_ingestion.processors.fact_extractor import extract_facts_from_entities
from rocket_ingestion.processors.question_generator import TemplateQuestionGenerator


def test_template_question_generation_and_canonical_answer_mapping() -> None:
    saturn = NormalizedEntityRecord(
        entity_id="ent_saturn_00000000",
        canonical_label="Saturn",
        normalized_label="saturn",
        locale="en",
        entity_type="planet",
        external_ids={"wikidata_qid": "Q193"},
        properties={"has_property": "prominent ring system"},
        source_references=[
            SourceReference(
                source="wikidata",
                source_record_id="Q193",
                raw_record_id="raw_saturn",
                collection_run_id="run-qg",
                source_version="wdqs-live",
                license_id="CC0-1.0",
                source_uri="https://www.wikidata.org/wiki/Q193",
                retrieved_at=datetime.now(UTC),
            )
        ],
        resolution_status="resolved",
        confidence=1.0,
    )
    japan = NormalizedEntityRecord(
        entity_id="ent_japan_000000000",
        canonical_label="Japan",
        normalized_label="japan",
        locale="en",
        entity_type="country",
        external_ids={"wikidata_qid": "Q17"},
        properties={"capital": "Tokyo"},
        source_references=[
            SourceReference(
                source="wikidata",
                source_record_id="Q17",
                raw_record_id="raw_japan",
                collection_run_id="run-qg",
                source_version="wdqs-live",
                license_id="CC0-1.0",
                source_uri="https://www.wikidata.org/wiki/Q17",
                retrieved_at=datetime.now(UTC),
            )
        ],
        resolution_status="resolved",
        confidence=1.0,
    )

    entities = [saturn, japan]
    facts, _ = extract_facts_from_entities(collection_run_id="run-qg", entities=entities)
    candidates = TemplateQuestionGenerator().generate(facts, {e.entity_id: e for e in entities})

    assert len(candidates) == 2
    saturn_q = next(c for c in candidates if c.subject_entity_id == saturn.entity_id)
    assert saturn_q.question_text == "Which planet is known for its prominent ring system?"
    assert saturn_q.canonical_answer.display_label == "Saturn"
    assert saturn_q.canonical_answer.entity_id == saturn.entity_id
    assert saturn_q.editorial_status == "pending_review"

    japan_q = next(c for c in candidates if c.subject_entity_id == japan.entity_id)
    assert japan_q.question_text == "What is the capital of Japan?"
    assert japan_q.canonical_answer.display_label == "Tokyo"
