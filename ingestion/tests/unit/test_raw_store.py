from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

import pytest

from rocket_ingestion.models.collection_metadata import (
    CheckpointState,
    CollectionManifest,
    LicenseMetadata,
)
from rocket_ingestion.models.source_record import (
    RawWikidataRecord,
    compute_deterministic_record_id,
)
from rocket_ingestion.storage.manifest import (
    load_checkpoint,
    load_manifest,
    save_checkpoint,
    save_manifest,
)
from rocket_ingestion.storage.raw_store import RawStore, atomic_write_bytes


def _sample_record(qid: str = "Q16") -> RawWikidataRecord:
    return RawWikidataRecord(
        record_id=compute_deterministic_record_id("wikidata", qid),
        source_record_id=qid,
        source_version="wdqs-live",
        collection_run_id="run-1",
        retrieved_at=datetime.now(UTC),
        license_id="CC0-1.0",
        qid=qid,
        label_en="Canada",
        source_uri=f"https://www.wikidata.org/wiki/{qid}",
        raw_payload={"qid": qid},
    )


def test_deterministic_record_id() -> None:
    id1 = compute_deterministic_record_id("wikidata", "Q16")
    id2 = compute_deterministic_record_id("wikidata", "Q16")
    id3 = compute_deterministic_record_id("wordnet", "Q16")
    assert id1 == id2
    assert id1 != id3
    assert len(id1) == 32


def test_atomic_write_handles_interrupted_write(tmp_path: Path) -> None:
    target = tmp_path / "record.json"
    with (
        patch("rocket_ingestion.storage.raw_store.os.replace", side_effect=OSError("disk error")),
        pytest.raises(OSError, match="disk error"),
    ):
        atomic_write_bytes(target, b'{"hello": "world"}')

    assert not target.exists()
    assert list(tmp_path.glob("*.tmp.*")) == []


def test_raw_store_refuses_overwrite_and_separates_runs(tmp_path: Path) -> None:
    store1 = RawStore(tmp_path, "wikidata", "run-a")
    store1.initialize(resume=False)
    assert store1.write_record(_sample_record("Q16")) is True
    # Duplicate within same run is skipped
    assert store1.write_record(_sample_record("Q16")) is False

    # Re-initializing same run without resume=True must fail
    store1_dup = RawStore(tmp_path, "wikidata", "run-a")
    with pytest.raises(FileExistsError):
        store1_dup.initialize(resume=False)

    # Separate run has its own isolated directory
    store2 = RawStore(tmp_path, "wikidata", "run-b")
    store2.initialize(resume=False)
    assert store2.write_record(_sample_record("Q16")) is True
    assert store1.list_record_ids() == store2.list_record_ids()


def test_manifest_and_checkpoint_roundtrip(tmp_path: Path) -> None:
    cp_path = tmp_path / "checkpoint.json"
    assert load_checkpoint(cp_path) is None

    cp = CheckpointState(
        source="wikidata",
        collection_run_id="run-1",
        cursor={"last_qid_num": 42},
        batches_completed=2,
        records_collected=50,
        updated_at=datetime.now(UTC),
    )
    save_checkpoint(cp_path, cp)
    loaded_cp = load_checkpoint(cp_path)
    assert loaded_cp is not None
    assert loaded_cp.cursor["last_qid_num"] == 42

    manifest_path = tmp_path / "manifest.json"
    manifest = CollectionManifest(
        collection_run_id="run-1",
        source="wikidata",
        source_version="wdqs-live",
        collector_version="0.1.0",
        status="completed",
        started_at=datetime.now(UTC),
        scope={"scope": "countries"},
        record_count=50,
        license_metadata=LicenseMetadata(
            license_id="CC0-1.0",
            license_name="CC0 1.0",
            license_url="https://creativecommons.org/publicdomain/zero/1.0/",
            attribution="Wikidata contributors",
            commercial_use_permitted=True,
        ),
        checkpoint=cp,
    )
    save_manifest(manifest_path, manifest)
    loaded_manifest = load_manifest(manifest_path)
    assert loaded_manifest.record_count == 50
    assert loaded_manifest.license_metadata.license_id == "CC0-1.0"
