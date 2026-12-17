from __future__ import annotations

from datetime import UTC, datetime

from rocket_ingestion.models.entity_candidate import EntityCandidate
from rocket_ingestion.models.normalized_record import (
    NormalizedLexicalRecord,
    SourceReference,
)
from rocket_ingestion.processors.deduplicator import detect_and_merge_duplicates
from rocket_ingestion.processors.entity_resolver import EntityResolver


def test_deduplicator_tracks_all_categories_and_preserves_provenance() -> None:
    now = datetime.now(UTC)
    ref1 = SourceReference(
        source="wikidata",
        source_record_id="Q16",
        raw_record_id="raw_1",
        collection_run_id="run-d",
        source_version="wdqs-live",
        license_id="CC0-1.0",
        retrieved_at=now,
    )
    ref2 = SourceReference(
        source="wikidata",
        source_record_id="Q16",
        raw_record_id="raw_2",
        collection_run_id="run-d",
        source_version="wdqs-live",
        license_id="CC0-1.0",
        retrieved_at=now,
    )
    c1 = EntityCandidate(
        candidate_id="c1",
        source="wikidata",
        source_record_id="Q16",
        canonical_label="Canada",
        normalized_label="canada",
        locale="en",
        entity_type="country",
        external_ids={"wikidata_qid": "Q16"},
        source_reference=ref1,
    )
    c2 = EntityCandidate(
        candidate_id="c2",
        source="wikidata",
        source_record_id="Q16",
        canonical_label="Canada",
        normalized_label="canada",
        locale="en",
        entity_type="country",
        external_ids={"wikidata_qid": "Q16"},
        source_reference=ref2,
    )

    resolved = EntityResolver().resolve_batch([c1, c2])

    lex1 = NormalizedLexicalRecord(
        record_id="lex1" + "0" * 12,
        synset_offset="00021939",
        part_of_speech="n",
        lemmas=["planet"],
        normalized_lemmas=["planet"],
        gloss="celestial body",
        source_version="3.1",
        source_references=[
            SourceReference(
                source="wordnet",
                source_record_id="n:00021939",
                raw_record_id="wn_raw_1",
                collection_run_id="run-d",
                source_version="3.1",
                license_id="Princeton-WordNet-3.1",
                retrieved_at=now,
            )
        ],
    )
    lex2 = lex1.model_copy(
        update={
            "record_id": "lex2" + "0" * 12,
            "source_references": [
                SourceReference(
                    source="wordnet",
                    source_record_id="n:00021939",
                    raw_record_id="wn_raw_2",
                    collection_run_id="run-d",
                    source_version="3.1",
                    license_id="Princeton-WordNet-3.1",
                    retrieved_at=now,
                )
            ],
        }
    )

    entities, deduped_lex, report = detect_and_merge_duplicates(
        collection_run_id="run-d",
        candidates=[c1, c2],
        decisions=resolved.decisions,
        entities=resolved.entities,
        lexical_records=[lex1, lex2],
    )

    assert len(entities) == 1
    assert len(entities[0].source_references) == 2
    assert len(report.source_record_duplicates) == 1
    assert len(report.entity_duplicates) == 1
    assert len(deduped_lex) == 1
    assert len(deduped_lex[0].source_references) == 2
    assert len(report.lexical_duplicates) == 1
