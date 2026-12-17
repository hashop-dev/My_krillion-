from __future__ import annotations

import json
from pathlib import Path

import httpx

from rocket_ingestion.cli import main
from rocket_ingestion.clients.http_client import RateLimitedHttpClient
from rocket_ingestion.collectors.wikidata import WikidataCollector
from rocket_ingestion.models.collection_metadata import CollectionRequest

WD_FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "wikidata"
WN_FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "wordnet_sample"


def test_d3_process_wikidata_and_wordnet_end_to_end_idempotent(tmp_path: Path, capsys: object) -> None:
    raw_dir = tmp_path / "raw"
    norm_dir = tmp_path / "normalized"
    rev_dir = tmp_path / "review"

    page1 = json.loads((WD_FIXTURES / "countries_page1.json").read_text(encoding="utf-8"))

    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=page1)

    with RateLimitedHttpClient(
        user_agent="RocketTest/1.0 (mailto:test@example.com)",
        min_interval_seconds=0.0,
        transport=httpx.MockTransport(handler),
    ) as http:
        WikidataCollector(http_client=http).collect(
            CollectionRequest(
                collection_run_id="wd-d3-run",
                output_dir=raw_dir,
                scope="countries",
                batch_size=2,
                max_records=2,
            )
        )

    assert main(
        [
            "process",
            "--run-id",
            "wd-d3-run",
            "--source",
            "wikidata",
            "--raw-dir",
            str(raw_dir),
            "--normalized-dir",
            str(norm_dir),
            "--review-dir",
            str(rev_dir),
        ]
    ) == 0

    first_manifest = json.loads((norm_dir / "wd-d3-run" / "manifest.json").read_text(encoding="utf-8"))
    assert first_manifest["entity_count"] == 2
    assert first_manifest["lexical_record_count"] == 0

    # Re-running produces equivalent deterministic output
    assert main(
        [
            "process",
            "--run-id",
            "wd-d3-run",
            "--raw-dir",
            str(raw_dir),
            "--normalized-dir",
            str(norm_dir),
            "--review-dir",
            str(rev_dir),
        ]
    ) == 0
    second_manifest = json.loads((norm_dir / "wd-d3-run" / "manifest.json").read_text(encoding="utf-8"))
    assert second_manifest["entity_count"] == first_manifest["entity_count"]

    # WordNet run keeps lexical records separate from entities
    assert main(
        [
            "collect",
            "wordnet",
            "--output-dir",
            str(raw_dir),
            "--wordnet-path",
            str(WN_FIXTURE),
            "--scope",
            "noun",
            "--max-records",
            "2",
            "--run-id",
            "wn-d3-run",
        ]
    ) == 0
    assert main(
        [
            "process",
            "--run-id",
            "wn-d3-run",
            "--raw-dir",
            str(raw_dir),
            "--normalized-dir",
            str(norm_dir),
            "--review-dir",
            str(rev_dir),
        ]
    ) == 0
    wn_manifest = json.loads((norm_dir / "wn-d3-run" / "manifest.json").read_text(encoding="utf-8"))
    assert wn_manifest["entity_count"] == 0
    assert wn_manifest["lexical_record_count"] == 2
