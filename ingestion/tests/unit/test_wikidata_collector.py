from __future__ import annotations

import json
from pathlib import Path

import httpx

from rocket_ingestion.clients.http_client import RateLimitedHttpClient
from rocket_ingestion.collectors.wikidata import WikidataCollector
from rocket_ingestion.models.collection_metadata import CollectionRequest
from rocket_ingestion.storage.manifest import load_checkpoint, load_manifest

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "wikidata"


def test_wikidata_pagination_and_manifest(tmp_path: Path) -> None:
    page1 = json.loads((FIXTURES / "countries_page1.json").read_text(encoding="utf-8"))
    page2 = json.loads((FIXTURES / "countries_page2.json").read_text(encoding="utf-8"))
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        query = request.url.params["query"]
        calls.append(query)
        if "FILTER(?qidNum > 0)" in query:
            return httpx.Response(200, json=page1)
        if "FILTER(?qidNum > 17)" in query:
            return httpx.Response(200, json=page2)
        return httpx.Response(200, json={"results": {"bindings": []}})

    with RateLimitedHttpClient(
        user_agent="RocketTest/1.0 (mailto:test@example.com)",
        min_interval_seconds=0.0,
        transport=httpx.MockTransport(handler),
    ) as http:
        collector = WikidataCollector(http_client=http)
        result = collector.collect(
            CollectionRequest(
                collection_run_id="wd-test-run",
                output_dir=tmp_path,
                scope="countries",
                batch_size=2,
                max_records=10,
            )
        )

    assert result.status == "completed"
    assert result.record_count == 3
    assert result.error_count == 0
    assert len(calls) == 2

    manifest = load_manifest(tmp_path / "wikidata" / "wd-test-run" / "manifest.json")
    assert len(manifest.successful_batches) == 2
    assert manifest.license_metadata.license_id == "CC0-1.0"
    assert manifest.checkpoint is not None
    assert manifest.checkpoint.cursor["last_qid_num"] == 30


def test_wikidata_checkpoint_resume(tmp_path: Path) -> None:
    page1 = json.loads((FIXTURES / "countries_page1.json").read_text(encoding="utf-8"))
    page2 = json.loads((FIXTURES / "countries_page2.json").read_text(encoding="utf-8"))

    # First run: max_records=2 -> stops after page1 with checkpoint at Q17
    def handler1(request: httpx.Request) -> httpx.Response:
        assert "FILTER(?qidNum > 0)" in request.url.params["query"]
        return httpx.Response(200, json=page1)

    with RateLimitedHttpClient(
        user_agent="RocketTest/1.0 (mailto:test@example.com)",
        min_interval_seconds=0.0,
        transport=httpx.MockTransport(handler1),
    ) as http1:
        res1 = WikidataCollector(http_client=http1).collect(
            CollectionRequest(
                collection_run_id="wd-resume-run",
                output_dir=tmp_path,
                scope="countries",
                batch_size=2,
                max_records=2,
            )
        )
    assert res1.record_count == 2
    cp = load_checkpoint(tmp_path / "wikidata" / "wd-resume-run" / "checkpoint.json")
    assert cp is not None and cp.cursor["last_qid_num"] == 17

    # Resume run: max_records=5 -> resumes from ?qidNum > 17 and fetches Q30
    def handler2(request: httpx.Request) -> httpx.Response:
        assert "FILTER(?qidNum > 17)" in request.url.params["query"]
        return httpx.Response(200, json=page2)

    with RateLimitedHttpClient(
        user_agent="RocketTest/1.0 (mailto:test@example.com)",
        min_interval_seconds=0.0,
        transport=httpx.MockTransport(handler2),
    ) as http2:
        res2 = WikidataCollector(http_client=http2).collect(
            CollectionRequest(
                collection_run_id="wd-resume-run",
                output_dir=tmp_path,
                scope="countries",
                batch_size=2,
                max_records=5,
                resume=True,
            )
        )

    assert res2.record_count == 3
    assert res2.status == "completed"


def test_wikidata_invalid_qid_missing_label_and_duplicates_logged(tmp_path: Path) -> None:
    malformed = json.loads((FIXTURES / "malformed_records.json").read_text(encoding="utf-8"))

    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=malformed)

    with RateLimitedHttpClient(
        user_agent="RocketTest/1.0 (mailto:test@example.com)",
        min_interval_seconds=0.0,
        transport=httpx.MockTransport(handler),
    ) as http:
        res = WikidataCollector(http_client=http).collect(
            CollectionRequest(
                collection_run_id="wd-err-run",
                output_dir=tmp_path,
                scope="countries",
                batch_size=10,
                max_records=10,
            )
        )

    assert res.status == "completed_with_errors"
    assert res.record_count == 1
    assert res.duplicate_count == 1
    assert res.error_count == 2
    manifest = load_manifest(tmp_path / "wikidata" / "wd-err-run" / "manifest.json")
    error_types = {err.error_type for err in manifest.errors}
    assert error_types == {"InvalidQid", "MissingEnglishLabel"}
