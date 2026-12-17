from __future__ import annotations

from datetime import UTC, datetime

from rocket_ingestion.models.evidence import EvidenceRecord
from rocket_ingestion.models.normalized_record import (
    NormalizedEntityRecord,
    NormalizedLexicalRecord,
    SourceReference,
)
from rocket_ingestion.models.question_candidate import CanonicalAnswer, QuestionCandidate
from rocket_ingestion.processors.alias_curator import generate_alias_candidates


def test_alias_generation_classifications_dedup_and_runtime_compatibility() -> None:
    now = datetime.now(UTC)
    ref = SourceReference(
        source="wikidata",
        source_record_id="Q30",
        raw_record_id="raw_us",
        collection_run_id="run-al",
        source_version="wdqs-live",
        license_id="CC0-1.0",
        retrieved_at=now,
    )
    ev = EvidenceRecord(
        evidence_id="ev_us_0001",
        source="wikidata",
        source_record_id="Q30",
        external_id="Q30",
        property_id="P36",
        supporting_value="United States of America",
        collection_run_id="run-al",
        retrieved_at=now,
        license_id="CC0-1.0",
    )
    us_entity = NormalizedEntityRecord(
        entity_id="ent_us_0000000000",
        canonical_label="United States of America",
        normalized_label="united states of america",
        locale="en",
        entity_type="country",
        external_ids={"wikidata_qid": "Q30"},
        alternative_labels=["United States", "  United   States ", "US"],
        source_references=[ref],
        resolution_status="resolved",
        confidence=1.0,
    )
    q = QuestionCandidate(
        question_id="q_us_0001",
        fact_id="fact_us_0001",
        question_text="Which country has Washington, D.C. as its capital?",
        locale="en",
        category="geography",
        subject_entity_id=us_entity.entity_id,
        canonical_answer=CanonicalAnswer(
            entity_id=us_entity.entity_id,
            display_label="United States of America",
            normalized_label="united states of america",
            answer_type="entity",
            source_identifier="Q30",
            evidence_ids=[ev.evidence_id],
        ),
        evidence=[ev],
        generation_method="deterministic_template",
        generation_version="1.0.0",
        template_id="tpl_test",
        validation_status="validated",
        source_references=[ref],
        content_hash="a" * 64,
    )
    wn_lex = NormalizedLexicalRecord(
        record_id="wn_us_0000000000",
        synset_offset="09044862",
        part_of_speech="n",
        lemmas=["United States of America", "the States"],
        normalized_lemmas=["united states of america", "the states"],
        gloss="North American republic",
        source_version="3.1",
        source_references=[
            SourceReference(
                source="wordnet",
                source_record_id="n:09044862",
                raw_record_id="wn_raw",
                collection_run_id="run-al",
                source_version="3.1",
                license_id="Princeton-WordNet-3.1",
                retrieved_at=now,
            )
        ],
    )

    aliases = generate_alias_candidates(
        candidates=[q],
        entities_by_id={us_entity.entity_id: us_entity},
        lexical_records=[wn_lex],
        editorial_additions={q.question_id: ["U.S.", "x" * 205]},
    )

    # Never auto-approved
    pending = [a for a in aliases if a.review_status == "pending_review"]
    rejected = [a for a in aliases if a.review_status == "rejected"]
    assert len(pending) >= 4
    assert len(rejected) == 1
    assert rejected[0].classification == "invalid"

    by_norm = {a.normalized_alias: a for a in pending}
    assert by_norm["usa"].classification == "abbreviation"
    assert by_norm["america"].classification == "ambiguous"
    assert by_norm["the states"].classification == "related_but_not_equivalent"
    # Duplicate "  United   States " collapsed into single "united states"
    assert sum(1 for a in pending if a.normalized_alias == "united states") == 1
