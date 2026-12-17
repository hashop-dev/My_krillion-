from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from rocket_ingestion.cli import main
from rocket_ingestion.models.normalized_record import NormalizedEntityRecord, SourceReference
from rocket_ingestion.storage.normalized_store import NormalizedStore


def test_d4b_cli_end_to_end_curation_workflow(tmp_path: Path, capsys: object) -> None:
    norm_dir = tmp_path / "normalized"
    facts_dir = tmp_path / "facts"
    questions_dir = tmp_path / "questions"
    curation_dir = tmp_path / "curation"
    sv_dir = tmp_path / "score_versions"
    review_dir = tmp_path / "review"

    store = NormalizedStore(norm_dir, "run-d4b-cli")
    store.initialize()
    store.write_entity(
        NormalizedEntityRecord(
            entity_id="ent_jp_0000000000",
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
                    raw_record_id="raw_jp",
                    collection_run_id="run-d4b-cli",
                    source_version="wdqs-live",
                    license_id="CC0-1.0",
                    retrieved_at=datetime.now(UTC),
                )
            ],
            resolution_status="resolved",
            confidence=1.0,
        )
    )

    assert main(
        [
            "build-question-candidates",
            "--run-id",
            "run-d4b-cli",
            "--normalized-dir",
            str(norm_dir),
            "--facts-dir",
            str(facts_dir),
            "--questions-dir",
            str(questions_dir),
            "--review-dir",
            str(review_dir),
        ]
    ) == 0

    assert main(
        [
            "generate-alias-candidates",
            "--run-id",
            "run-d4b-cli",
            "--normalized-dir",
            str(norm_dir),
            "--questions-dir",
            str(questions_dir),
            "--curation-dir",
            str(curation_dir),
            "--score-versions-dir",
            str(sv_dir),
            "--review-dir",
            str(review_dir),
        ]
    ) == 0

    assert main(
        [
            "classify-difficulty",
            "--run-id",
            "run-d4b-cli",
            "--facts-dir",
            str(facts_dir),
            "--questions-dir",
            str(questions_dir),
            "--curation-dir",
            str(curation_dir),
            "--score-versions-dir",
            str(sv_dir),
            "--review-dir",
            str(review_dir),
        ]
    ) == 0

    assert main(
        [
            "create-score-version",
            "--name",
            "v1-draft",
            "--tier-config",
            '{"COMMON":10,"RARE":60}',
            "--score-versions-dir",
            str(sv_dir),
        ]
    ) == 0

    assert main(
        [
            "assign-rarity",
            "--run-id",
            "run-d4b-cli",
            "--score-version",
            "v1-draft",
            "--tier-code",
            "COMMON",
            "--questions-dir",
            str(questions_dir),
            "--curation-dir",
            str(curation_dir),
            "--score-versions-dir",
            str(sv_dir),
            "--review-dir",
            str(review_dir),
        ]
    ) == 0

    assert main(
        [
            "quality-report",
            "--run-id",
            "run-d4b-cli",
            "--questions-dir",
            str(questions_dir),
            "--curation-dir",
            str(curation_dir),
            "--score-versions-dir",
            str(sv_dir),
            "--review-dir",
            str(review_dir),
        ]
    ) == 0

    assert main(
        [
            "export-editorial-review",
            "--run-id",
            "run-d4b-cli",
            "--questions-dir",
            str(questions_dir),
            "--curation-dir",
            str(curation_dir),
            "--score-versions-dir",
            str(sv_dir),
            "--review-dir",
            str(review_dir),
        ]
    ) == 0

    bundles = json.loads((curation_dir / "run-d4b-cli" / "editorial_review_bundles.json").read_text(encoding="utf-8"))
    assert len(bundles) == 1
    qid = bundles[0]["question_id"]

    assert main(
        [
            "review-decision",
            "--run-id",
            "run-d4b-cli",
            "--candidate-id",
            qid,
            "--decision",
            "approve",
            "--rationale",
            "Verified capital of Japan",
            "--questions-dir",
            str(questions_dir),
            "--curation-dir",
            str(curation_dir),
            "--score-versions-dir",
            str(sv_dir),
            "--review-dir",
            str(review_dir),
        ]
    ) == 0
