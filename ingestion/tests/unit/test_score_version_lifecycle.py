from __future__ import annotations

from datetime import UTC, datetime

import psycopg
import pytest

from rocket_ingestion.importers.pg_importer import RocketPostgresImporter
from rocket_ingestion.models.curation import (
    DifficultyClassification,
    EditorialReviewBundle,
    RarityAssignment,
    ScoreVersionRecord,
)
from rocket_ingestion.models.evidence import EvidenceRecord
from rocket_ingestion.models.normalized_record import SourceReference
from rocket_ingestion.models.question_candidate import CanonicalAnswer
from rocket_ingestion.processors.score_version_manager import (
    activate_score_version_in_db,
    approve_score_version_strict,
    validate_score_version_for_approval,
)


def _db_reachable() -> bool:
    try:
        with psycopg.connect(
            "postgresql://supabase_admin:postgres@127.0.0.1:54322/rocket_test",
            connect_timeout=2,
        ):
            return True
    except psycopg.Error:
        return False


def _sv(
    *,
    name: str = "v1",
    tier_config: dict[str, int] | None = None,
    status: str = "draft",
) -> ScoreVersionRecord:
    return ScoreVersionRecord(
        score_version_id="sv_c2_0001",
        version_name=name,
        tier_config={"COMMON": 10, "RARE": 60} if tier_config is None else tier_config,
        status=status,  # type: ignore[arg-type]
        created_at=datetime.now(UTC),
    )


def _approved_bundle(
    *,
    qid: str = "q_c2_0001",
    sv_id: str = "sv_c2_0001",
    tier_code: str | None = "COMMON",
    points: int | None = 10,
    rarity_status: str = "draft",
) -> EditorialReviewBundle:
    now = datetime.now(UTC)
    ev = EvidenceRecord(
        evidence_id=f"ev_{qid}",
        source="wikidata",
        source_record_id="Q17",
        external_id="Q17",
        property_id="P36",
        supporting_value="Tokyo",
        collection_run_id="run-c2",
        retrieved_at=now,
        license_id="CC0-1.0",
    )
    ref = SourceReference(
        source="wikidata",
        source_record_id="Q17",
        raw_record_id=f"raw_{qid}",
        collection_run_id="run-c2",
        source_version="wdqs-live",
        license_id="CC0-1.0",
        retrieved_at=now,
    )
    return EditorialReviewBundle(
        question_id=qid,
        question_text="What is the capital of Japan?",
        locale="en",
        category="geography",
        canonical_answer=CanonicalAnswer(
            display_label="Tokyo",
            normalized_label="tokyo",
            answer_type="entity",
            source_identifier="Q1490",
            evidence_ids=[ev.evidence_id],
        ),
        evidence=[ev],
        difficulty=DifficultyClassification(
            question_id=qid,
            difficulty="easy",
            rationale="Direct recall",
            classification_version="1.0.0",
            classified_at=now,
        ),
        rarity=RarityAssignment(
            assignment_id=f"rar_{qid}",
            question_id=qid,
            canonical_answer_label="Tokyo",
            score_version_id=sv_id,
            score_version_name="v1",
            tier_code=tier_code,
            points=points,
            rationale="Common",
            status=rarity_status,  # type: ignore[arg-type]
            assigned_at=now,
        ),
        source_references=[ref],
        validation_status="validated",
        editorial_status="approved",
    )


def test_score_version_validation_rules_and_strict_approval() -> None:
    # 1. Missing tier_config
    r_empty = validate_score_version_for_approval(score_version=_sv(tier_config={}))
    assert not r_empty.valid
    assert r_empty.issues[0].code == "MISSING_TIER_CONFIG"

    # 2. Duplicate tier codes (case-insensitive)
    r_dup = validate_score_version_for_approval(
        score_version=_sv(tier_config={"RARE": 60, "rare": 50})
    )
    assert not r_dup.valid
    assert any(i.code == "DUPLICATE_TIER_CODE" for i in r_dup.issues)

    # 3. Invalid point values
    r_neg = validate_score_version_for_approval(score_version=_sv(tier_config={"COMMON": -5}))
    assert not r_neg.valid
    assert any(i.code == "INVALID_POINT_VALUE" for i in r_neg.issues)

    # 4. Missing rarity assignment & inconsistent score_version reference
    b_missing = _approved_bundle(rarity_status="unresolved", tier_code=None, points=None)
    b_wrong_sv = _approved_bundle(qid="q_c2_0002", sv_id="sv_other")
    r_inc = validate_score_version_for_approval(
        score_version=_sv(),
        bundles=[b_missing, b_wrong_sv],
    )
    assert not r_inc.valid
    codes = {i.code for i in r_inc.issues}
    assert {"MISSING_RARITY_ASSIGNMENT", "INCONSISTENT_SCORE_VERSION"} <= codes

    # 5. Valid approval & rejection of repeated approval
    b_ok = _approved_bundle()
    approved_sv, rep = approve_score_version_strict(
        score_version=_sv(),
        reviewer_id="lead-1",
        bundles=[b_ok],
    )
    assert approved_sv.status == "approved"
    assert approved_sv.approved_by == "lead-1"
    assert rep.valid

    with pytest.raises(ValueError, match="repeated approval"):
        approve_score_version_strict(score_version=approved_sv, reviewer_id="lead-2")


@pytest.mark.skipif(not _db_reachable(), reason="Local Supabase PostgreSQL (127.0.0.1:54322) not reachable")
def test_activate_score_version_in_db_permission_and_lifecycle() -> None:
    with psycopg.connect("postgresql://supabase_admin:postgres@127.0.0.1:54322/rocket_test") as conn:
        try:
            sv_draft = _sv()
            b_ok = _approved_bundle()
            sv_approved, approval_rep = approve_score_version_strict(
                score_version=sv_draft, reviewer_id="lead-1", bundles=[b_ok]
            )
            assert approval_rep.config_sha256

            # Non-importer role rejected
            with pytest.raises(PermissionError, match="rocket_importer"):
                activate_score_version_in_db(
                    conn=conn,
                    score_version=sv_draft,
                    approval_report=approval_rep,
                    mode="unlimited",
                    version_number=1,
                )

            # Unapproved draft rejected even as rocket_importer
            conn.execute("SET LOCAL ROLE rocket_importer")
            with pytest.raises(ValueError, match="unapproved"):
                activate_score_version_in_db(
                    conn=conn,
                    score_version=sv_draft,
                    approval_report=approval_rep,
                    mode="unlimited",
                    version_number=1,
                )

            # Activation without expected_content_hashes fails closed
            empty_rep = approval_rep.model_copy(update={"expected_content_hashes": []})
            with pytest.raises(ValueError, match="expected_content_hashes"):
                activate_score_version_in_db(
                    conn=conn,
                    score_version=sv_approved,
                    approval_report=empty_rep,
                    mode="unlimited",
                    version_number=1,
                )

            # Configuration modified after approval fails config_sha256 check
            sv_tampered = sv_approved.model_copy(update={"tier_config": {"COMMON": 999}})
            with pytest.raises(ValueError, match="integrity check failed"):
                activate_score_version_in_db(
                    conn=conn,
                    score_version=sv_tampered,
                    approval_report=approval_rep,
                    mode="unlimited",
                    version_number=1,
                )

            # Import bundle under draft score_version
            RocketPostgresImporter().import_bundles(
                conn=conn,
                collection_run_id="run-c2",
                bundles=[b_ok],
                score_version=sv_draft,
                mode="unlimited",
                score_version_number=1,
            )

            # Complete rarity import succeeds
            conn.execute("SET LOCAL ROLE rocket_importer")
            act_report = activate_score_version_in_db(
                conn=conn,
                score_version=sv_approved,
                approval_report=approval_rep,
                mode="unlimited",
                version_number=1,
            )
            assert act_report.db_status == "active"
            assert act_report.assigned_rarity_count == 1

            # Second version in same mode rejected because an active version already exists
            with pytest.raises(ValueError, match="active score_version already exists"):
                activate_score_version_in_db(
                    conn=conn,
                    score_version=sv_approved,
                    approval_report=approval_rep,
                    mode="unlimited",
                    version_number=2,
                )
        finally:
            conn.rollback()
            conn.execute(
                """
                TRUNCATE TABLE
                  public.rarity_scores,
                  public.score_versions,
                  public.question_answers,
                  public.accepted_aliases,
                  public.entities,
                  public.question_revisions,
                  public.questions,
                  public.data_sources
                CASCADE
                """
            )
            conn.commit()
