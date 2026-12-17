from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from rocket_ingestion.cli import main
from rocket_ingestion.models.normalized_record import NormalizedEntityRecord, SourceReference
from rocket_ingestion.storage.normalized_store import NormalizedStore


def test_d4a_cli_build_question_candidates_end_to_end(tmp_path: Path, capsys: object) -> None:
    norm_dir = tmp_path / "normalized"
    facts_dir = tmp_path / "facts"
    questions_dir = tmp_path / "questions"
    review_dir = tmp_path / "review"

    store = NormalizedStore(norm_dir, "run-cli-d4a")
    store.initialize()
    store.write_entity(
        NormalizedEntityRecord(
            entity_id="ent_ca_0000000000",
            canonical_label="Canada",
            normalized_label="canada",
            locale="en",
            entity_type="country",
            external_ids={"wikidata_qid": "Q16"},
            properties={"capital": "Ottawa", "iso_3166_1_alpha2": "CA"},
            source_references=[
                SourceReference(
                    source="wikidata",
                    source_record_id="Q16",
                    raw_record_id="raw_ca",
                    collection_run_id="run-cli-d4a",
                    source_version="wdqs-live",
                    license_id="CC0-1.0",
                    source_uri="https://www.wikidata.org/wiki/Q16",
                    retrieved_at=datetime.now(UTC),
                )
            ],
            resolution_status="resolved",
            confidence=1.0,
        )
    )

    rc = main(
        [
            "build-question-candidates",
            "--run-id",
            "run-cli-d4a",
            "--normalized-dir",
            str(norm_dir),
            "--facts-dir",
            str(facts_dir),
            "--questions-dir",
            str(questions_dir),
            "--review-dir",
            str(review_dir),
        ]
    )
    assert rc == 0
    captured = capsys.readouterr()  # type: ignore[attr-defined]
    summary = json.loads(captured.out)
    assert summary["facts_extracted"] == 2
    assert summary["candidates_generated"] == 2
    assert summary["validated_count"] == 2
