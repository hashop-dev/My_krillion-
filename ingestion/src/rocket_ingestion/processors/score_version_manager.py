"""Strict score-version validation, editorial approval, and PostgreSQL activation (D5-C2)."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Literal

import psycopg

from rocket_ingestion.models.curation import (
    EditorialReviewBundle,
    RarityAssignment,
    ScoreVersionApprovalReport,
    ScoreVersionRecord,
    ScoreVersionValidationIssue,
)
from rocket_ingestion.processors.rarity_curator import approve_score_version


def validate_score_version_for_approval(
    *,
    score_version: ScoreVersionRecord,
    bundles: list[EditorialReviewBundle] | None = None,
    rarities: dict[str, RarityAssignment] | None = None,
) -> ScoreVersionApprovalReport:
    """
    Validates a `ScoreVersionRecord` configuration and (if supplied) rarity assignment
    completeness and consistency across editorial bundles.
    """
    issues: list[ScoreVersionValidationIssue] = []
    tier_cfg = score_version.tier_config

    if not tier_cfg:
        issues.append(
            ScoreVersionValidationIssue(
                code="MISSING_TIER_CONFIG",
                message="Score version tier_config is empty; explicit tier definitions are required",
            )
        )
    else:
        seen_lower: dict[str, str] = {}
        for raw_code, points in tier_cfg.items():
            cleaned = raw_code.strip()
            if not cleaned:
                issues.append(
                    ScoreVersionValidationIssue(
                        code="INVALID_TIER_CODE",
                        message="Tier code must be a non-empty string",
                    )
                )
                continue
            lowered = cleaned.lower()
            if lowered in seen_lower:
                issues.append(
                    ScoreVersionValidationIssue(
                        code="DUPLICATE_TIER_CODE",
                        message=f"Duplicate tier code {cleaned!r} conflicts with {seen_lower[lowered]!r}",
                    )
                )
            else:
                seen_lower[lowered] = cleaned

            if isinstance(points, bool) or not isinstance(points, int) or points < 0:
                issues.append(
                    ScoreVersionValidationIssue(
                        code="INVALID_POINT_VALUE",
                        message=f"Tier {cleaned!r} has invalid point value {points!r} (must be integer >= 0)",
                    )
                )

    checked_q = 0
    assigned_rarities = 0
    if bundles is not None:
        rarity_map = rarities or {}
        for b in bundles:
            if b.editorial_status != "approved":
                continue
            checked_q += 1
            if b.answer_reviews:
                approved_entries = [
                    ar for ar in b.answer_reviews if ar.editorial_status == "approved"
                ]
                if not approved_entries:
                    issues.append(
                        ScoreVersionValidationIssue(
                            code="MISSING_RARITY_ASSIGNMENT",
                            message=f"Approved question {b.question_id} has no approved answers",
                        )
                    )
                    continue
                for ar in approved_entries:
                    rar = ar.rarity
                    if rar is None or rar.status == "unresolved" or not rar.tier_code or rar.points is None:
                        issues.append(
                            ScoreVersionValidationIssue(
                                code="MISSING_RARITY_ASSIGNMENT",
                                message=(
                                    f"Approved question {b.question_id} answer "
                                    f"{ar.answer.display_label!r} lacks a resolved rarity assignment"
                                ),
                            )
                        )
                        continue
                    if rar.score_version_id != score_version.score_version_id:
                        issues.append(
                            ScoreVersionValidationIssue(
                                code="INCONSISTENT_SCORE_VERSION",
                                message=(
                                    f"Question {b.question_id} answer {ar.answer.display_label!r} rarity "
                                    f"references score_version_id {rar.score_version_id!r}, "
                                    f"expected {score_version.score_version_id!r}"
                                ),
                            )
                        )
                        continue
                    if rar.tier_code not in tier_cfg or tier_cfg[rar.tier_code] != rar.points:
                        issues.append(
                            ScoreVersionValidationIssue(
                                code="INCONSISTENT_TIER_POINTS",
                                message=(
                                    f"Question {b.question_id} answer {ar.answer.display_label!r} tier "
                                    f"{rar.tier_code!r} ({rar.points}) does not match score_version tier_config"
                                ),
                            )
                        )
                        continue
                    assigned_rarities += 1
            else:
                rar = rarity_map.get(b.question_id) or b.rarity
                if rar is None or rar.status == "unresolved" or not rar.tier_code or rar.points is None:
                    issues.append(
                        ScoreVersionValidationIssue(
                            code="MISSING_RARITY_ASSIGNMENT",
                            message=f"Approved question {b.question_id} lacks a resolved rarity assignment",
                        )
                    )
                    continue
                if rar.score_version_id != score_version.score_version_id:
                    issues.append(
                        ScoreVersionValidationIssue(
                            code="INCONSISTENT_SCORE_VERSION",
                            message=(
                                f"Question {b.question_id} rarity references score_version_id "
                                f"{rar.score_version_id!r}, expected {score_version.score_version_id!r}"
                            ),
                        )
                    )
                    continue
                if rar.tier_code not in tier_cfg or tier_cfg[rar.tier_code] != rar.points:
                    issues.append(
                        ScoreVersionValidationIssue(
                            code="INCONSISTENT_TIER_POINTS",
                            message=(
                                f"Question {b.question_id} tier {rar.tier_code!r} ({rar.points}) "
                                f"does not match score_version tier_config"
                            ),
                        )
                    )
                    continue
                assigned_rarities += 1

    valid = len(issues) == 0
    return ScoreVersionApprovalReport(
        score_version_id=score_version.score_version_id,
        version_name=score_version.version_name,
        staging_status=score_version.status,
        valid=valid,
        issues=issues,
        checked_questions_count=checked_q,
        assigned_rarity_count=assigned_rarities,
        approved_by=score_version.approved_by,
        approved_at=score_version.approved_at,
        summary=(
            f"Score version {score_version.version_name!r} is valid"
            if valid
            else f"Score version {score_version.version_name!r} failed validation with {len(issues)} issue(s)"
        ),
    )


def compute_score_version_config_sha256(
    *,
    score_version: ScoreVersionRecord,
    expected_content_hashes: list[str],
) -> str:
    payload = {
        "score_version_id": score_version.score_version_id,
        "version_name": score_version.version_name,
        "tier_config": score_version.tier_config,
        "expected_content_hashes": sorted(set(expected_content_hashes)),
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def approve_score_version_strict(
    *,
    score_version: ScoreVersionRecord,
    reviewer_id: str,
    bundles: list[EditorialReviewBundle] | None = None,
    rarities: dict[str, RarityAssignment] | None = None,
) -> tuple[ScoreVersionRecord, ScoreVersionApprovalReport]:
    """
    Validates and explicitly approves a `draft` ScoreVersionRecord.
    Rejects repeated approval requests or invalid/incomplete configurations.
    """
    if not reviewer_id.strip():
        raise ValueError("reviewer_id is required for score-version approval")
    if score_version.status != "draft":
        raise ValueError(
            f"Score version {score_version.version_name!r} has status {score_version.status!r}; "
            "repeated approval or mutation of non-draft versions is prohibited"
        )

    report = validate_score_version_for_approval(
        score_version=score_version,
        bundles=bundles,
        rarities=rarities,
    )
    if not report.valid:
        summary_msg = "; ".join(f"{i.code}: {i.message}" for i in report.issues)
        raise ValueError(f"Score version {score_version.version_name!r} failed validation: {summary_msg}")

    expected_hashes: list[str] = []
    # Use deterministic single- or multi-answer content_hash when bundles are provided
    if bundles:
        from rocket_ingestion.models.question_candidate import compute_multi_answer_content_hash
        from rocket_ingestion.processors.text_normalizer import (
            normalize_answer_alias_candidate,
            normalize_comparison_key,
            normalize_display_label,
        )

        computed_hashes: set[str] = set()
        for b in bundles:
            if b.editorial_status != "approved":
                continue
            if b.answer_reviews:
                ans_norms = [
                    normalize_answer_alias_candidate(
                        normalize_display_label(ar.answer.display_label), locale=b.locale
                    )
                    for ar in b.answer_reviews
                    if ar.editorial_status == "approved"
                ]
            else:
                ans_norms = [
                    normalize_answer_alias_candidate(
                        normalize_display_label(b.canonical_answer.display_label), locale=b.locale
                    )
                ]
            computed_hashes.add(
                compute_multi_answer_content_hash(
                    normalized_question=normalize_comparison_key(
                        normalize_display_label(b.question_text), locale=b.locale
                    ),
                    normalized_answers=ans_norms,
                    locale=b.locale,
                    category=b.category,
                )
            )
        expected_hashes = sorted(computed_hashes)

    approved = approve_score_version(score_version=score_version, reviewer_id=reviewer_id.strip())
    cfg_hash = compute_score_version_config_sha256(
        score_version=approved,
        expected_content_hashes=expected_hashes,
    )
    final_report = report.model_copy(
        update={
            "staging_status": approved.status,
            "expected_content_hashes": expected_hashes,
            "config_sha256": cfg_hash,
            "approved_by": approved.approved_by,
            "approved_at": approved.approved_at,
            "summary": f"Score version {approved.version_name!r} approved by {approved.approved_by}",
        }
    )
    return approved, final_report


def activate_score_version_in_db(
    *,
    conn: psycopg.Connection[tuple[object, ...]],
    score_version: ScoreVersionRecord,
    approval_report: ScoreVersionApprovalReport,
    mode: Literal["unlimited", "daily"],
    version_number: int,
) -> ScoreVersionApprovalReport:
    """
    Activates an explicitly `approved` staging ScoreVersionRecord in PostgreSQL (`draft` -> `active`)
    using the restricted `rocket_importer` role. Fails closed if approval evidence or
    expected_content_hashes are missing/tampered, and serializes concurrent activations per mode.
    """
    with conn.cursor() as cur:
        cur.execute("SELECT current_user::text")
        row = cur.fetchone()
        active_role = str(row[0]) if row else ""
    if active_role != "rocket_importer":
        raise PermissionError(
            f"Score version activation must run as 'rocket_importer', got {active_role!r}"
        )

    if score_version.status != "approved":
        raise ValueError(
            f"Cannot activate unapproved score version {score_version.version_name!r} "
            f"(staging status={score_version.status!r})"
        )

    if not approval_report.expected_content_hashes:
        raise ValueError("Cannot activate score version without expected_content_hashes in approval_report")

    expected_sha = compute_score_version_config_sha256(
        score_version=score_version,
        expected_content_hashes=approval_report.expected_content_hashes,
    )
    if approval_report.config_sha256 != expected_sha:
        raise ValueError(
            "Approval configuration integrity check failed: score_version or expected_content_hashes "
            "were modified after approval"
        )

    expected_set = set(approval_report.expected_content_hashes)

    with conn.cursor() as cur:
        # Serialize concurrent activations for the same mode
        cur.execute(
            "SELECT pg_advisory_xact_lock(hashtext('rocket_score_version_activate:' || %s))",
            (mode,),
        )
        cur.execute(
            """
            SELECT score_version_id::text
            FROM public.score_versions
            WHERE mode = %s AND status = 'active'
            LIMIT 1
            """,
            (mode,),
        )
        if cur.fetchone() is not None:
            raise ValueError(f"An active score_version already exists for mode {mode!r}")

        cur.execute(
            """
            SELECT score_version_id::text, status, tier_config
            FROM public.score_versions
            WHERE mode = %s AND version_number = %s
            LIMIT 1
            FOR UPDATE
            """,
            (mode, version_number),
        )
        sv_row = cur.fetchone()
        if sv_row is None:
            raise ValueError(f"No DB score_versions row found for ({mode}, v{version_number})")
        db_sv_id, db_status, db_cfg = str(sv_row[0]), str(sv_row[1]), sv_row[2]
        if db_status != "draft":
            raise ValueError(
                f"DB score_version ({mode}, v{version_number}) has status {db_status!r}; expected 'draft'"
            )
        if db_cfg != score_version.tier_config:
            raise ValueError(
                f"DB tier_config does not match approved staging score_version {score_version.version_name!r}"
            )

        cur.execute(
            "SELECT count(*)::int FROM public.rarity_scores WHERE score_version_id = %s",
            (db_sv_id,),
        )
        rar_row = cur.fetchone()
        rar_count = int(str(rar_row[0])) if rar_row else 0
        expected_rar_count = (
            approval_report.assigned_rarity_count
            if approval_report.assigned_rarity_count > 0
            else len(expected_set)
        )
        if rar_count != expected_rar_count:
            raise ValueError(
                f"Rarity assignment count mismatch for ({mode}, v{version_number}): "
                f"expected {expected_rar_count}, found {rar_count}"
            )

        cur.execute(
            """
            SELECT DISTINCT qr.content_hash
            FROM public.rarity_scores rs
            JOIN public.question_answers qa ON qa.mapping_id = rs.mapping_id
            JOIN public.question_revisions qr
              ON qr.question_id = qa.question_id AND qr.revision = qa.question_revision
            WHERE rs.score_version_id = %s
            """,
            (db_sv_id,),
        )
        found_hashes = {str(r[0]) for r in cur.fetchall()}
        missing = sorted(expected_set - found_hashes)
        if missing:
            raise ValueError(
                f"Partial rarity import: {len(missing)} expected question(s) lack rarity_scores "
                f"for ({mode}, v{version_number})"
            )
        unexpected = sorted(found_hashes - expected_set)
        if unexpected:
            raise ValueError(
                f"Unexpected rarity assignments: {len(unexpected)} unapproved/unexpected question(s) "
                f"found for ({mode}, v{version_number})"
            )

        cur.execute(
            """
            UPDATE public.score_versions
            SET status = 'active', published_at = clock_timestamp()
            WHERE score_version_id = %s AND status = 'draft'
            RETURNING published_at
            """,
            (db_sv_id,),
        )
        pub_at = cur.fetchone()[0]  # type: ignore[index]

    return approval_report.model_copy(
        update={
            "db_status": "active",
            "assigned_rarity_count": rar_count,
            "activated_at": pub_at if isinstance(pub_at, datetime) else datetime.now(UTC),
            "summary": f"Activated DB score_version ({mode}, v{version_number}) as rocket_importer",
        }
    )
