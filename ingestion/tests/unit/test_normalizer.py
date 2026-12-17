from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from rocket_ingestion.models.collection_metadata import CollectionManifest, LicenseMetadata
from rocket_ingestion.models.source_record import (
    RawWikidataRecord,
    compute_deterministic_record_id,
)
from rocket_ingestion.processors.normalizer import normalize_raw_run
from rocket_ingestion.processors.text_normalizer import (
    normalize_answer_alias_candidate,
    normalize_comparison_key,
    normalize_display_label,
    normalize_source_identifier,
    validate_utf8_text,
)
from rocket_ingestion.storage.manifest import save_manifest
from rocket_ingestion.storage.raw_store import RawStore


def test_text_normalization_nfkc_whitespace_case_and_utf8() -> None:
    # NFKC: full-width 'Ａｌｂｅｒｔ' + non-breaking space + extra spaces
    raw = "\u00a0Ａｌｂｅｒｔ   \t Einstein  "
    assert normalize_display_label(raw) == "Albert Einstein"
    assert normalize_comparison_key(raw, locale="en") == "albert einstein"
    # Accents and punctuation preserved (no aggressive stripping)
    assert normalize_comparison_key("  Café   St. Louis! ", locale="en") == "café st. louis!"
    assert normalize_answer_alias_candidate("  Rose   Quartz ", locale="en") == "rose quartz"

    # Turkish locale-aware case folding
    assert normalize_comparison_key("İSTANBUL", locale="tr") == "istanbul"

    # Invalid UTF-8 bytes & surrogates rejected
    with pytest.raises(UnicodeDecodeError):
        validate_utf8_text(b"\xff\xfe")
    with pytest.raises(UnicodeEncodeError):
        validate_utf8_text("bad\ud800text")

    # Over-length alias rejected
    with pytest.raises(ValueError, match="1..200"):
        normalize_answer_alias_candidate("a" * 201)


def test_identifier_normalization() -> None:
    assert normalize_source_identifier("wikidata", "http://www.wikidata.org/entity/q937") == "Q937"
    assert normalize_source_identifier("wordnet", "N:00021939") == "n:00021939"
    with pytest.raises(ValueError, match="Invalid Wikidata QID"):
        normalize_source_identifier("wikidata", "Q0")


def test_normalize_raw_run_handles_invalid_files_without_mutating_raw(tmp_path: Path) -> None:
    store = RawStore(tmp_path, "wikidata", "run-norm-1")
    store.initialize(resume=False)
    rec = RawWikidataRecord(
        record_id=compute_deterministic_record_id("wikidata", "Q16"),
        source_record_id="Q16",
        source_version="wdqs-live",
        collection_run_id="run-norm-1",
        retrieved_at=datetime.now(UTC),
        license_id="CC0-1.0",
        qid="Q16",
        label_en="  Canada  ",
        entity_type="Country",
        source_uri="https://www.wikidata.org/wiki/Q16",
        raw_payload={"aliases_en": ["Dominion of Canada"]},
    )
    store.write_record(rec)
    # Write one corrupt JSON file alongside valid record
    (store.records_dir / "corrupt.json").write_bytes(b"\xff\xfe{bad")

    save_manifest(
        store.manifest_path,
        CollectionManifest(
            collection_run_id="run-norm-1",
            source="wikidata",
            source_version="wdqs-live",
            collector_version="0.1.0",
            status="completed",
            started_at=datetime.now(UTC),
            scope={"scope": "countries"},
            record_count=1,
            license_metadata=LicenseMetadata(
                license_id="CC0-1.0",
                license_name="CC0",
                license_url="https://creativecommons.org/publicdomain/zero/1.0/",
                attribution="Wikidata",
                commercial_use_permitted=True,
            ),
        ),
    )

    result = normalize_raw_run(raw_root=tmp_path, source="wikidata", run_id="run-norm-1")
    assert len(result.entity_candidates) == 1
    assert result.entity_candidates[0].canonical_label == "Canada"
    assert result.entity_candidates[0].alternative_labels == ["Dominion of Canada"]
    assert len(result.invalid_records) == 1
    # Raw record file untouched
    raw_loaded = json.loads(store.record_path(rec.record_id).read_text(encoding="utf-8"))
    assert raw_loaded["label_en"] == "  Canada  "
