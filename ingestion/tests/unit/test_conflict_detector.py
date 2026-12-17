from __future__ import annotations

from datetime import UTC, datetime

from rocket_ingestion.models.duplicate_result import DuplicateReport
from rocket_ingestion.models.entity_candidate import EntityCandidate, RedirectMapping
from rocket_ingestion.models.normalized_record import SourceReference
from rocket_ingestion.processors.conflict_detector import detect_conflicts
from rocket_ingestion.processors.entity_resolver import EntityResolver


def test_conflict_detector_flags_deprecated_ambiguous_and_invalid() -> None:
    cand_dep = EntityCandidate(
        candidate_id="c_dep",
        source="wikidata",
        source_record_id="Q99999",
        canonical_label="Old Entity",
        normalized_label="old entity",
        locale="en",
        entity_type="misc",
        external_ids={"wikidata_qid": "Q99999"},
        redirect=RedirectMapping(
            source="wikidata",
            from_id="Q99999",
            to_id=None,
            is_deprecated=True,
            reason="Deprecated QID without redirect target",
        ),
        source_reference=SourceReference(
            source="wikidata",
            source_record_id="Q99999",
            raw_record_id="raw_dep",
            collection_run_id="run-conf",
            source_version="wdqs-live",
            license_id="CC0-1.0",
            retrieved_at=datetime.now(UTC),
        ),
    )

    resolved = EntityResolver().resolve_batch([cand_dep])
    items = detect_conflicts(
        collection_run_id="run-conf",
        source="wikidata",
        candidates=[cand_dep],
        decisions=resolved.decisions,
        entities=resolved.entities,
        duplicate_report=DuplicateReport(collection_run_id="run-conf"),
        invalid_raw_records=[{"file": "bad.json", "error_type": "UnicodeDecodeError", "message": "bad utf8"}],
    )

    classifications = {item.classification for item in items}
    assert classifications == {"ambiguous_needs_review", "invalid_source_record"}
