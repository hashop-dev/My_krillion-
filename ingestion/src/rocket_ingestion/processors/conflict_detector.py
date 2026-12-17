"""Conflict detection and machine-readable review queue generation (D3)."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime

from rocket_ingestion.models.duplicate_result import DuplicateReport
from rocket_ingestion.models.entity_candidate import EntityCandidate
from rocket_ingestion.models.normalized_record import NormalizedEntityRecord
from rocket_ingestion.models.resolution_result import ResolutionDecision, ReviewQueueItem


def _make_review_id(run_id: str, source: str, source_record_id: str, issue_code: str) -> str:
    raw = f"{run_id}:{source}:{source_record_id}:{issue_code}"
    return f"rev_{hashlib.sha256(raw.encode()).hexdigest()[:16]}"


def detect_conflicts(
    *,
    collection_run_id: str,
    source: str,
    candidates: list[EntityCandidate],
    decisions: list[ResolutionDecision],
    entities: list[NormalizedEntityRecord],
    duplicate_report: DuplicateReport,
    invalid_raw_records: list[dict[str, str]],
) -> list[ReviewQueueItem]:
    """
    Collects all invalid, unresolved, ambiguous, conflicting, and duplicate
    findings into deterministic `ReviewQueueItem` records.
    """
    now = datetime.now(UTC)
    items: list[ReviewQueueItem] = []
    candidates_by_id = {c.candidate_id: c for c in candidates}

    # 1. Invalid raw records from Stage 1-2
    for inv in invalid_raw_records:
        file_name = inv.get("file", "unknown")
        items.append(
            ReviewQueueItem(
                review_id=_make_review_id(collection_run_id, source, file_name, inv.get("error_type", "InvalidRaw")),
                collection_run_id=collection_run_id,
                classification="invalid_source_record",
                source=source,
                source_record_id=file_name,
                issue_code=inv.get("error_type", "InvalidSourceRecord"),
                message=inv.get("message", "Invalid source record"),
                details=inv,
                created_at=now,
            )
        )

    # 2. Resolution decisions that are not cleanly resolved
    for dec in decisions:
        if dec.status == "resolved":
            continue
        cand = candidates_by_id.get(dec.candidate_id)
        items.append(
            ReviewQueueItem(
                review_id=_make_review_id(
                    collection_run_id, dec.source, dec.source_record_id, dec.status
                ),
                collection_run_id=collection_run_id,
                classification=dec.status,
                source=dec.source,
                source_record_id=dec.source_record_id,
                raw_record_id=cand.source_reference.raw_record_id if cand else None,
                issue_code=dec.status.upper(),
                message=dec.reason,
                details={
                    "candidate_id": dec.candidate_id,
                    "supporting_evidence": dec.supporting_evidence,
                    "candidate_matches": [m.model_dump(mode="json") for m in dec.candidate_matches],
                },
                created_at=now,
            )
        )

    # 3. Duplicate source records
    for dup in duplicate_report.source_record_duplicates:
        items.append(
            ReviewQueueItem(
                review_id=_make_review_id(
                    collection_run_id, source, dup.duplicate_key, "DUPLICATE_SOURCE_RECORD"
                ),
                collection_run_id=collection_run_id,
                classification="duplicate_source_record",
                source=source,
                source_record_id=dup.duplicate_key,
                issue_code="DUPLICATE_SOURCE_RECORD",
                message=dup.notes,
                details={
                    "member_ids": dup.member_ids,
                    "retained_source_records": dup.retained_source_records,
                },
                created_at=now,
            )
        )

    # 4. Conflicting canonical labels or language mismatches on resolved entities
    for entity in entities:
        if len(entity.alternative_labels) > 0:
            # Flag if multiple distinct canonical labels came from different source records
            # with conflicting casing/wording (distinct normalized labels)
            distinct_norm = {entity.normalized_label}
            for alt in entity.alternative_labels:
                distinct_norm.add(alt.strip().lower())
            if len(distinct_norm) > 1 and len(entity.source_references) > 1:
                items.append(
                    ReviewQueueItem(
                        review_id=_make_review_id(
                            collection_run_id,
                            "entity",
                            entity.entity_id,
                            "CONFLICTING_CANONICAL_LABELS",
                        ),
                        collection_run_id=collection_run_id,
                        classification="ambiguous_needs_review",
                        source=entity.source_references[0].source,
                        source_record_id=entity.entity_id,
                        issue_code="CONFLICTING_CANONICAL_LABELS",
                        message=(
                            f"Entity {entity.entity_id} has multiple distinct labels across source records: "
                            f"{[entity.canonical_label, *entity.alternative_labels]}"
                        ),
                        details={
                            "canonical_label": entity.canonical_label,
                            "alternative_labels": entity.alternative_labels,
                            "external_ids": entity.external_ids,
                        },
                        created_at=now,
                    )
                )

    return items
