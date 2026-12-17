"""Content-readiness evaluation across all 7 Rocket lifecycle stages (D5-C1)."""

from __future__ import annotations

from datetime import UTC, datetime

from rocket_ingestion.models.curation import (
    ContentReadinessReport,
    EditorialReviewBundle,
    ReadinessBlocker,
    ScoreVersionRecord,
)
from rocket_ingestion.processors.answer_validator import APPROVED_LICENSES
from rocket_ingestion.processors.text_normalizer import normalize_answer_alias_candidate


def evaluate_content_readiness(
    *,
    collection_run_id: str,
    bundles: list[EditorialReviewBundle],
    score_version: ScoreVersionRecord | None = None,
    imported_question_ids: set[str] | None = None,
    collected_count: int | None = None,
    normalized_count: int | None = None,
) -> ContentReadinessReport:
    """
    Evaluates `EditorialReviewBundle`s for explicit editorial approval, provenance,
    licensing, canonical answer, alias, difficulty, and rarity completeness.
    Never auto-approves or mutates any record.
    """
    imported_ids = imported_question_ids or set()
    import_verified = imported_question_ids is not None
    blockers: list[ReadinessBlocker] = []
    staging_ready_ids: list[str] = []
    publishable_ids: list[str] = []
    blocked_ids: list[str] = []

    validated_count = 0
    reviewed_count = 0
    approved_count = 0
    imported_count = 0

    for b in bundles:
        qid = b.question_id
        q_blockers: list[ReadinessBlocker] = []

        if b.validation_status == "validated":
            validated_count += 1
        else:
            q_blockers.append(
                ReadinessBlocker(
                    question_id=qid,
                    blocker_code="VALIDATION_NOT_PASSED",
                    message=f"validation_status is {b.validation_status!r} ({'; '.join(b.validation_reasons) or 'see review queue'})",
                )
            )

        if b.decision_history:
            reviewed_count += 1

        if b.editorial_status == "approved":
            approved_count += 1
        else:
            q_blockers.append(
                ReadinessBlocker(
                    question_id=qid,
                    blocker_code="NOT_EDITORIALLY_APPROVED",
                    message=f"editorial_status is {b.editorial_status!r}",
                )
            )

        if qid in imported_ids:
            imported_count += 1

        # Evidence & licensing
        if not b.evidence or not b.source_references:
            q_blockers.append(
                ReadinessBlocker(
                    question_id=qid,
                    blocker_code="MISSING_EVIDENCE",
                    message="Missing supporting evidence or source_references",
                )
            )
        else:
            bad_lic = [ev.license_id for ev in b.evidence if ev.license_id not in APPROVED_LICENSES]
            if bad_lic:
                q_blockers.append(
                    ReadinessBlocker(
                        question_id=qid,
                        blocker_code="LICENSING_ISSUE",
                        message=f"Unapproved license(s): {sorted(set(bad_lic))}",
                    )
                )

        # Canonical answer
        try:
            normalize_answer_alias_candidate(b.canonical_answer.display_label, locale=b.locale)
        except ValueError as exc:
            q_blockers.append(
                ReadinessBlocker(
                    question_id=qid,
                    blocker_code="INVALID_CANONICAL_ANSWER",
                    message=str(exc),
                )
            )

        # Pending aliases
        if b.pending_aliases:
            q_blockers.append(
                ReadinessBlocker(
                    question_id=qid,
                    blocker_code="UNAPPROVED_ALIASES_PENDING",
                    message=f"{len(b.pending_aliases)} alias candidate(s) still pending editorial review",
                )
            )

        # Difficulty & Rarity
        if b.difficulty is None:
            q_blockers.append(
                ReadinessBlocker(
                    question_id=qid,
                    blocker_code="MISSING_DIFFICULTY",
                    message="Missing difficulty classification",
                )
            )

        if (
            b.rarity is None
            or b.rarity.status == "unresolved"
            or not b.rarity.tier_code
            or b.rarity.points is None
        ):
            q_blockers.append(
                ReadinessBlocker(
                    question_id=qid,
                    blocker_code="MISSING_RARITY",
                    message="Rarity assignment is missing or unresolved",
                )
            )
        elif score_version is not None and (
            not score_version.tier_config or b.rarity.tier_code not in score_version.tier_config
        ):
                q_blockers.append(
                    ReadinessBlocker(
                        question_id=qid,
                        blocker_code="UNKNOWN_RARITY_TIER",
                        message=f"Tier {b.rarity.tier_code!r} not in score_version {score_version.version_name!r}",
                    )
                )

        if q_blockers:
            blocked_ids.append(qid)
            blockers.extend(q_blockers)
        else:
            staging_ready_ids.append(qid)
            if not import_verified:
                blocked_ids.append(qid)
                blockers.append(
                    ReadinessBlocker(
                        question_id=qid,
                        blocker_code="IMPORT_STATUS_UNVERIFIED",
                        message="Database import status could not be verified (DB unavailable or not queried)",
                    )
                )
            elif qid not in imported_ids:
                blocked_ids.append(qid)
                blockers.append(
                    ReadinessBlocker(
                        question_id=qid,
                        blocker_code="NOT_IMPORTED_TO_DATABASE",
                        message="Question is staging-ready but has not been imported into PostgreSQL",
                    )
                )
            else:
                publishable_ids.append(qid)

    stage_counts = {
        "collected": collected_count if collected_count is not None else len(bundles),
        "normalized": normalized_count if normalized_count is not None else len(bundles),
        "validated": validated_count,
        "editorially_reviewed": reviewed_count,
        "approved": approved_count,
        "imported": imported_count,
        "publishable": len(publishable_ids),
    }

    return ContentReadinessReport(
        collection_run_id=collection_run_id,
        generated_at=datetime.now(UTC),
        import_verified=import_verified,
        stage_counts=stage_counts,
        staging_ready_question_ids=sorted(staging_ready_ids),
        publishable_question_ids=sorted(publishable_ids),
        blocked_question_ids=sorted(blocked_ids),
        blockers=blockers,
        summary=(
            f"{len(publishable_ids)}/{len(bundles)} question(s) imported & publishable "
            f"({len(staging_ready_ids)} staging-ready); {len(blocked_ids)} blocked."
        ),
    )
