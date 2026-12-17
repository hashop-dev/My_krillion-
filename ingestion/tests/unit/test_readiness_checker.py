from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from rocket_ingestion.cli import main
from rocket_ingestion.models.alias_candidate import AliasCandidate
from rocket_ingestion.models.curation import (
    DifficultyClassification,
    EditorialDecisionEntry,
    EditorialReviewBundle,
    RarityAssignment,
    ScoreVersionRecord,
)
from rocket_ingestion.models.evidence import EvidenceRecord
from rocket_ingestion.models.normalized_record import SourceReference
from rocket_ingestion.models.question_candidate import CanonicalAnswer
from rocket_ingestion.processors.readiness_checker import evaluate_content_readiness
from rocket_ingestion.storage.curation_store import CurationStagingStore


def _bundle(
    *,
    qid: str,
    editorial_status: str = "approved",
    validation_status: str = "validated",
    license_id: str = "CC0-1.0",
    with_evidence: bool = True,
    with_difficulty: bool = True,
    rarity_status: str = "draft",
    tier_code: str | None = "COMMON",
    pending_alias: bool = False,
) -> tuple[EditorialReviewBundle, ScoreVersionRecord]:
    now = datetime.now(UTC)
    ev = EvidenceRecord(
        evidence_id=f"ev_{qid}",
        source="wikidata",
        source_record_id="Q17",
        external_id="Q17",
        property_id="P36",
        supporting_value="Tokyo",
        collection_run_id="run-c1",
        retrieved_at=now,
        license_id=license_id,
    )
    ref = SourceReference(
        source="wikidata",
        source_record_id="Q17",
        raw_record_id="raw_j",
        collection_run_id="run-c1",
        source_version="wdqs-live",
        license_id=license_id,
        retrieved_at=now,
    )
    sv = ScoreVersionRecord(
        score_version_id="sv_c1_0001",
        version_name="v1",
        tier_config={"COMMON": 10, "RARE": 60},
        status="draft",
        created_at=now,
    )
    pending = (
        [
            AliasCandidate(
                alias_id=f"al_{qid}",
                question_id=qid,
                canonical_answer_id="Q1490",
                alias_text="Edo",
                normalized_alias="edo",
                locale="en",
                classification="contextual_equivalent",
                source="wikidata",
                source_record_id="Q1490",
                evidence_ids=[ev.evidence_id],
                generation_method="entity_alternative_label",
                confidence=0.6,
                rationale="Pending",
                review_status="pending_review",
            )
        ]
        if pending_alias
        else []
    )
    bundle = EditorialReviewBundle(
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
        evidence=[ev] if with_evidence else [],
        pending_aliases=pending,
        difficulty=(
            DifficultyClassification(
                question_id=qid,
                difficulty="easy",
                rationale="Direct recall",
                classification_version="1.0.0",
                classified_at=now,
            )
            if with_difficulty
            else None
        ),
        rarity=RarityAssignment(
            assignment_id=f"rar_{qid}",
            question_id=qid,
            canonical_answer_label="Tokyo",
            score_version_id=sv.score_version_id,
            score_version_name=sv.version_name,
            tier_code=tier_code,
            points=10 if tier_code == "COMMON" else None,
            rationale="Common",
            status=rarity_status,  # type: ignore[arg-type]
            assigned_at=now,
        ),
        source_references=[ref] if with_evidence else [],
        validation_status=validation_status,  # type: ignore[arg-type]
        editorial_status=editorial_status,  # type: ignore[arg-type]
        decision_history=(
            [
                EditorialDecisionEntry(
                    decision="approve",
                    reviewer_id="ed-1",
                    rationale="Verified",
                    decided_at=now,
                )
            ]
            if editorial_status == "approved"
            else []
        ),
    )
    return bundle, sv


def test_readiness_checker_identifies_publishable_and_all_blocker_categories() -> None:
    b_ok, sv = _bundle(qid="q_ok_0001")
    b_unapproved, _ = _bundle(qid="q_unapp_2", editorial_status="pending_review")
    b_no_ev, _ = _bundle(qid="q_noev_03", with_evidence=False)
    b_lic, _ = _bundle(qid="q_lic_004", license_id="CC-BY-NC-4.0")
    b_alias, _ = _bundle(qid="q_al_0005", pending_alias=True)
    b_rar, _ = _bundle(qid="q_rar_006", rarity_status="unresolved", tier_code=None)
    b_ambig, _ = _bundle(qid="q_amb_007", validation_status="needs_review")

    report = evaluate_content_readiness(
        collection_run_id="run-c1",
        bundles=[b_ok, b_unapproved, b_no_ev, b_lic, b_alias, b_rar, b_ambig],
        score_version=sv,
        imported_question_ids={"q_ok_0001"},
        collected_count=10,
        normalized_count=8,
    )

    assert report.publishable_question_ids == ["q_ok_0001"]
    assert len(report.blocked_question_ids) == 6
    assert report.stage_counts == {
        "collected": 10,
        "normalized": 8,
        "validated": 6,
        "editorially_reviewed": 6,
        "approved": 6,
        "imported": 1,
        "publishable": 1,
    }
    codes = {blk.blocker_code for blk in report.blockers}
    assert {
        "NOT_EDITORIALLY_APPROVED",
        "MISSING_EVIDENCE",
        "LICENSING_ISSUE",
        "UNAPPROVED_ALIASES_PENDING",
        "MISSING_RARITY",
        "VALIDATION_NOT_PASSED",
    } <= codes


def test_readiness_and_list_approved_cli_commands(tmp_path: Path, capsys: object) -> None:
    b_ok, sv = _bundle(qid="q_cli_001")
    cstore = CurationStagingStore(
        questions_root=tmp_path / "questions",
        curation_root=tmp_path / "curation",
        score_versions_root=tmp_path / "score_versions",
        review_root=tmp_path / "review",
        collection_run_id="run-c1-cli",
    )
    (tmp_path / "questions" / "run-c1-cli" / "candidates").mkdir(parents=True, exist_ok=True)
    cstore.save_score_version(sv)
    cstore.write_editorial_bundles([b_ok])

    assert main(
        [
            "readiness-report",
            "--run-id",
            "run-c1-cli",
            "--score-version",
            "v1",
            "--questions-dir",
            str(tmp_path / "questions"),
            "--curation-dir",
            str(tmp_path / "curation"),
            "--score-versions-dir",
            str(tmp_path / "score_versions"),
            "--review-dir",
            str(tmp_path / "review"),
        ]
    ) == 0
    assert (tmp_path / "curation" / "run-c1-cli" / "readiness_report.json").is_file()

    assert main(
        [
            "list-approved",
            "--run-id",
            "run-c1-cli",
            "--score-version",
            "v1",
            "--questions-dir",
            str(tmp_path / "questions"),
            "--curation-dir",
            str(tmp_path / "curation"),
            "--score-versions-dir",
            str(tmp_path / "score_versions"),
            "--review-dir",
            str(tmp_path / "review"),
        ]
    ) == 0
    out = capsys.readouterr().out  # type: ignore[attr-defined]
    assert "q_cli_001" in out
    parsed_lines = json.loads(out[out.rfind('{\n  "collection_run_id"') :])
    # Without DB import verification, approved staging content is NOT falsely marked publishable
    assert parsed_lines["approved"][0]["publishable"] is False


def test_readiness_distinguishes_approved_not_imported_imported_not_publishable_and_db_unavailable() -> None:
    b_approved_not_imported, sv = _bundle(qid="q_app_no_imp")
    b_imported_not_pub, _ = _bundle(qid="q_imp_no_pub", pending_alias=True)
    b_full, _ = _bundle(qid="q_full_00001")

    # 1. With verified imported_question_ids
    report = evaluate_content_readiness(
        collection_run_id="run-c1-reg",
        bundles=[b_approved_not_imported, b_imported_not_pub, b_full],
        score_version=sv,
        imported_question_ids={"q_imp_no_pub", "q_full_00001"},
    )
    assert report.import_verified is True
    assert report.staging_ready_question_ids == ["q_app_no_imp", "q_full_00001"]
    assert report.publishable_question_ids == ["q_full_00001"]
    assert set(report.blocked_question_ids) == {"q_app_no_imp", "q_imp_no_pub"}
    assert report.stage_counts["approved"] == 3
    assert report.stage_counts["imported"] == 2
    assert report.stage_counts["publishable"] == 1

    # 2. With DB unavailable (imported_question_ids=None) -> zero false imported/publishable
    unverified = evaluate_content_readiness(
        collection_run_id="run-c1-reg",
        bundles=[b_full],
        score_version=sv,
        imported_question_ids=None,
    )
    assert unverified.import_verified is False
    assert unverified.stage_counts["imported"] == 0
    assert unverified.stage_counts["publishable"] == 0
    assert unverified.publishable_question_ids == []
    assert any(blk.blocker_code == "IMPORT_STATUS_UNVERIFIED" for blk in unverified.blockers)
