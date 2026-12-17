from __future__ import annotations

from datetime import UTC, datetime

from rocket_ingestion.models.normalized_record import NormalizedEntityRecord, SourceReference
from rocket_ingestion.processors.fact_extractor import extract_facts_from_entities


def _entity(
    *,
    entity_id: str,
    label: str,
    entity_type: str,
    properties: dict[str, object],
    license_id: str = "CC0-1.0",
) -> NormalizedEntityRecord:
    return NormalizedEntityRecord(
        entity_id=entity_id,
        canonical_label=label,
        normalized_label=label.lower(),
        locale="en",
        entity_type=entity_type,
        external_ids={"wikidata_qid": "Q17"},
        properties=dict(properties),
        source_references=[
            SourceReference(
                source="wikidata",
                source_record_id="Q17",
                raw_record_id="raw_q17",
                collection_run_id="run-fe",
                source_version="wdqs-live",
                license_id=license_id,
                source_uri="https://www.wikidata.org/wiki/Q17",
                retrieved_at=datetime.now(UTC),
            )
        ],
        resolution_status="resolved",
        confidence=1.0,
    )


def test_fact_extractor_extracts_allowed_properties_and_flags_unsupported_or_empty() -> None:
    japan = _entity(
        entity_id="ent_" + "1" * 16,
        label="Japan",
        entity_type="country",
        properties={
            "instance_of_qid": "Q6256",
            "capital": "Tokyo",
            "iso_3166_1_alpha2": "",
            "unlisted_trivia": "ignored",
            "qualifiers": {"capital": {"point_in_time": "2026"}},
        },
    )
    facts, reviews = extract_facts_from_entities(collection_run_id="run-fe", entities=[japan])

    assert len(facts) == 1
    assert facts[0].predicate_id == "P36"
    assert facts[0].object_value == "Tokyo"
    assert facts[0].qualifiers == {"point_in_time": "2026"}
    assert facts[0].evidence[0].source_record_id == "Q17"

    assert len(reviews) == 2
    assert all(r.category == "unsupported_fact" for r in reviews)
