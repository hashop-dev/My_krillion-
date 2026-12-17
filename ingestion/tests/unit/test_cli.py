from __future__ import annotations

import json
from pathlib import Path

from rocket_ingestion.cli import main

WORDNET_FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "wordnet_sample"


def test_cli_wikidata_dry_run(tmp_path: Path, capsys: object) -> None:
    exit_code = main(
        [
            "collect",
            "wikidata",
            "--output-dir",
            str(tmp_path),
            "--scope",
            "planets",
            "--batch-size",
            "5",
            "--max-records",
            "10",
            "--dry-run",
        ]
    )
    assert exit_code == 0


def test_cli_wordnet_collection(tmp_path: Path, capsys: object) -> None:
    exit_code = main(
        [
            "collect",
            "wordnet",
            "--output-dir",
            str(tmp_path),
            "--wordnet-path",
            str(WORDNET_FIXTURE),
            "--scope",
            "noun",
            "--batch-size",
            "1",
            "--max-records",
            "2",
            "--run-id",
            "cli-wn-test",
        ]
    )
    assert exit_code == 0
    captured = capsys.readouterr()  # type: ignore[attr-defined]
    payload = json.loads(captured.out)
    assert payload["record_count"] == 2
    assert payload["status"] == "completed"
