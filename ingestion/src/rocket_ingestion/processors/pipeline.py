"""End-to-end D3 processing orchestrator (normalize -> resolve -> deduplicate -> conflict detect)."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from rocket_ingestion.models.normalized_record import NormalizedManifest
from rocket_ingestion.processors.conflict_detector import detect_conflicts
from rocket_ingestion.processors.deduplicator import detect_and_merge_duplicates
from rocket_ingestion.processors.entity_resolver import EntityResolver
from rocket_ingestion.processors.normalizer import normalize_raw_run
from rocket_ingestion.storage.normalized_store import NormalizedStore
from rocket_ingestion.storage.review_store import ReviewStore


def run_d3_pipeline(
    *,
    raw_root: Path,
    normalized_root: Path,
    review_root: Path,
    source: str,
    run_id: str,
    limit: int | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """
    Executes the full D3 pipeline on an immutable D2 raw collection run.
    Raw files under `raw_root` are read-only and never modified.
    """
    norm_result = normalize_raw_run(
        raw_root=raw_root,
        source=source,
        run_id=run_id,
        limit=limit,
    )

    resolver = EntityResolver()
    res_output = resolver.resolve_batch(norm_result.entity_candidates)

    entities, lexical_records, dup_report = detect_and_merge_duplicates(
        collection_run_id=run_id,
        candidates=norm_result.entity_candidates,
        decisions=res_output.decisions,
        entities=res_output.entities,
        lexical_records=norm_result.lexical_records,
    )

    review_items = detect_conflicts(
        collection_run_id=run_id,
        source=source,
        candidates=norm_result.entity_candidates,
        decisions=res_output.decisions,
        entities=entities,
        duplicate_report=dup_report,
        invalid_raw_records=norm_result.invalid_records,
    )

    if dry_run:
        return {
            "collection_run_id": run_id,
            "source": source,
            "status": "dry_run",
            "entity_count": len(entities),
            "lexical_record_count": len(lexical_records),
            "duplicate_groups": dup_report.total_duplicate_groups,
            "review_count": len(review_items),
        }

    norm_store = NormalizedStore(normalized_root, run_id)
    norm_store.initialize()
    for entity in entities:
        norm_store.write_entity(entity)
    for lex in lexical_records:
        norm_store.write_lexical_record(lex)
    norm_store.write_duplicates(dup_report)

    review_store = ReviewStore(review_root, run_id)
    review_counts = review_store.write_all(review_items)

    manifest = NormalizedManifest(
        collection_run_id=run_id,
        processed_at=datetime.now(UTC),
        processing_version="d3-1.0.0",
        sources_processed=[source],
        entity_count=len(entities),
        lexical_record_count=len(lexical_records),
        duplicate_count=dup_report.total_duplicate_groups,
        review_counts=review_counts,
    )
    norm_store.write_manifest(manifest)

    return {
        "collection_run_id": run_id,
        "source": source,
        "status": "completed",
        "normalized_dir": str(norm_store.run_dir),
        "review_dir": str(review_store.run_dir),
        "entity_count": len(entities),
        "lexical_record_count": len(lexical_records),
        "duplicate_groups": dup_report.total_duplicate_groups,
        "review_counts": review_counts,
    }
