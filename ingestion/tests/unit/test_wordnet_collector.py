from __future__ import annotations

import json
from pathlib import Path

import pytest

from rocket_ingestion.collectors.wordnet import WordNetCollector
from rocket_ingestion.models.collection_metadata import CollectionRequest
from rocket_ingestion.storage.manifest import load_manifest

WORDNET_FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "wordnet_sample"


def test_wordnet_extracts_synsets_lemmas_pos_and_license(tmp_path: Path) -> None:
    collector = WordNetCollector()
    res = collector.collect(
        CollectionRequest(
            collection_run_id="wn-test-run",
            output_dir=tmp_path,
            scope="all",
            batch_size=2,
            max_records=10,
            wordnet_path=WORDNET_FIXTURE,
        )
    )

    assert res.status == "completed"
    assert res.record_count == 5
    assert res.error_count == 0

    manifest = load_manifest(tmp_path / "wordnet" / "wn-test-run" / "manifest.json")
    assert manifest.source_version == "3.1"
    assert manifest.license_metadata.license_id == "Princeton-WordNet-3.1"
    assert manifest.license_metadata.notice_text is not None
    assert "PRINCETON UNIVERSITY" in manifest.license_metadata.notice_text

    records_dir = tmp_path / "wordnet" / "wn-test-run" / "records"
    records = [json.loads(p.read_text(encoding="utf-8")) for p in records_dir.glob("*.json")]
    assert len(records) == 5
    assert all(r["record_classification"] == "raw_lexical_record" for r in records)

    planet = next(r for r in records if r["synset_offset"] == "00021939")
    assert planet["part_of_speech"] == "n"
    assert planet["lemmas"] == ["planet", "major planet"]
    assert len(planet["relations"]) == 1


def test_wordnet_missing_files_raises_clear_error(tmp_path: Path) -> None:
    collector = WordNetCollector()
    empty_dir = tmp_path / "empty_wn"
    empty_dir.mkdir()

    with pytest.raises(FileNotFoundError, match="missing required files"):
        collector.collect(
            CollectionRequest(
                output_dir=tmp_path,
                scope="all",
                wordnet_path=empty_dir,
            )
        )


def test_wordnet_unsupported_version_raises_error(tmp_path: Path) -> None:
    bad_wn = tmp_path / "wn_30"
    dict_dir = bad_wn / "dict"
    dict_dir.mkdir(parents=True)
    for fname in ("data.noun", "data.verb", "data.adj", "data.adv"):
        (dict_dir / fname).write_text("  1 WordNet Release 3.0\n", encoding="utf-8")

    with pytest.raises(ValueError, match="3.1"):
        WordNetCollector().collect(
            CollectionRequest(
                output_dir=tmp_path,
                scope="all",
                wordnet_path=bad_wn,
            )
        )


def test_wordnet_duplicate_synset_and_checkpoint_resume(tmp_path: Path) -> None:
    wn_dup = tmp_path / "wn_dup"
    dict_dir = wn_dup / "dict"
    dict_dir.mkdir(parents=True)
    (dict_dir / "data.noun").write_text(
        "  1 WordNet Release 3.1\n"
        "00001740 03 n 01 entity 0 000 | existence\n"
        "00001740 03 n 01 entity 0 000 | existence\n"
        "00021939 04 n 01 planet 0 000 | celestial body\n",
        encoding="utf-8",
    )
    for fname in ("data.verb", "data.adj", "data.adv"):
        (dict_dir / fname).write_text("  1 WordNet Release 3.1\n", encoding="utf-8")

    res1 = WordNetCollector().collect(
        CollectionRequest(
            collection_run_id="wn-resume",
            output_dir=tmp_path / "out",
            scope="noun",
            batch_size=1,
            max_records=1,
            wordnet_path=wn_dup,
        )
    )
    assert res1.record_count == 1

    res2 = WordNetCollector().collect(
        CollectionRequest(
            collection_run_id="wn-resume",
            output_dir=tmp_path / "out",
            scope="noun",
            batch_size=1,
            max_records=5,
            wordnet_path=wn_dup,
            resume=True,
        )
    )
    assert res2.record_count == 2
    assert res2.duplicate_count == 1
