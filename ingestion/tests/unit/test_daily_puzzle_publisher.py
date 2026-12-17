from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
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
from rocket_ingestion.models.daily_puzzle import DailyPuzzleSelectionItem
from rocket_ingestion.models.evidence import EvidenceRecord
from rocket_ingestion.models.normalized_record import SourceReference
from rocket_ingestion.models.question_candidate import CanonicalAnswer
from rocket_ingestion.processors.daily_puzzle_publisher import (
    assemble_and_publish_daily_puzzle,
    inspect_published_daily_puzzle,
    parse_utc_puzzle_date,
    select_seven_diverse_questions,
)
from rocket_ingestion.processors.score_version_manager import (
    activate_score_version_in_db,
    approve_score_version_strict,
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


def _make_bundles(count: int) -> tuple[list[EditorialReviewBundle], ScoreVersionRecord]:
    now = datetime.now(UTC)
    sv = ScoreVersionRecord(
        score_version_id="sv_daily_c3",
        version_name="daily-v1",
        tier_config={"COMMON": 10, "RARE": 60},
        status="draft",
        created_at=now,
    )
    categories = ["geography", "science", "history", "arts"]
    bundles: list[EditorialReviewBundle] = []
    for i in range(1, count + 1):
        qid = f"q_c3_{i:04d}"
        ans_qid = f"Q{9000 + i}"
        cat = categories[(i - 1) % len(categories)]
        diff = ["easy", "medium", "hard"][(i - 1) % 3]
        ev = EvidenceRecord(
            evidence_id=f"ev_{qid}",
            source="wikidata",
            source_record_id=ans_qid,
            external_id=ans_qid,
            property_id="P36",
            supporting_value=f"Answer {i}",
            collection_run_id="run-c3",
            retrieved_at=now,
            license_id="CC0-1.0",
        )
        ref = SourceReference(
            source="wikidata",
            source_record_id=ans_qid,
            raw_record_id=f"raw_{qid}",
            collection_run_id="run-c3",
            source_version="wdqs-live",
            license_id="CC0-1.0",
            retrieved_at=now,
        )
        bundles.append(
            EditorialReviewBundle(
                question_id=qid,
                question_text=f"Daily test question #{i}?",
                locale="en",
                category=cat,
                canonical_answer=CanonicalAnswer(
                    display_label=f"Answer {i}",
                    normalized_label=f"answer {i}",
                    answer_type="entity",
                    source_identifier=ans_qid,
                    evidence_ids=[ev.evidence_id],
                ),
                evidence=[ev],
                difficulty=DifficultyClassification(
                    question_id=qid,
                    difficulty=diff,  # type: ignore[arg-type]
                    rationale="Test",
                    classification_version="1.0.0",
                    classified_at=now,
                ),
                rarity=RarityAssignment(
                    assignment_id=f"rar_{qid}",
                    question_id=qid,
                    canonical_answer_label=f"Answer {i}",
                    score_version_id=sv.score_version_id,
                    score_version_name=sv.version_name,
                    tier_code="COMMON",
                    points=10,
                    rationale="Test",
                    status="draft",
                    assigned_at=now,
                ),
                source_references=[ref],
                validation_status="validated",
                editorial_status="approved",
            )
        )
    return bundles, sv


def test_utc_date_validation_and_deterministic_selection() -> None:
    assert parse_utc_puzzle_date("2026-12-18").isoformat() == "2026-12-18"
    with pytest.raises(ValueError, match="YYYY-MM-DD"):
        parse_utc_puzzle_date("2026-12-18T00:00:00Z")
    with pytest.raises(ValueError, match="YYYY-MM-DD"):
        parse_utc_puzzle_date("18-12-2026")

    pool = [
        DailyPuzzleSelectionItem(
            position=1,
            db_question_id=f"db_q_{i}",
            question_revision=1,
            content_hash=f"hash_{i}",
            category=["geography", "science", "history", "arts"][i % 4],
            difficulty=(i % 3) + 1,
            prompt=f"Q{i}?",
            rarity_tier="COMMON",
            points=10,
        )
        for i in range(10)
    ]
    sel_a, _ = select_seven_diverse_questions(eligible=pool, puzzle_date="2026-12-18")
    sel_b, _ = select_seven_diverse_questions(eligible=pool, puzzle_date="2026-12-18")
    assert [s.db_question_id for s in sel_a] == [s.db_question_id for s in sel_b]
    assert [s.position for s in sel_a] == [1, 2, 3, 4, 5, 6, 7]

    with pytest.raises(ValueError, match="only 3 eligible"):
        select_seven_diverse_questions(eligible=pool[:3], puzzle_date="2026-12-18")


@pytest.mark.skipif(not _db_reachable(), reason="Local Supabase PostgreSQL (127.0.0.1:54322) not reachable")
def test_daily_puzzle_assembly_publication_and_idempotency() -> None:
    with psycopg.connect("postgresql://supabase_admin:postgres@127.0.0.1:54322/rocket_test") as conn:
        try:
            bundles, sv_draft = _make_bundles(8)
            sv_approved, approval_rep = approve_score_version_strict(
                score_version=sv_draft, reviewer_id="lead-1", bundles=bundles
            )

            # Non-importer role rejected
            with pytest.raises(PermissionError, match="rocket_importer"):
                assemble_and_publish_daily_puzzle(
                    conn=conn,
                    puzzle_date="2026-12-18",
                    score_version=sv_approved,
                    approval_report=approval_rep,
                )

            # Import 8 approved bundles under mode='daily' and activate score_version
            conn.execute("SET LOCAL ROLE rocket_importer")
            imp = RocketPostgresImporter().import_bundles(
                conn=conn,
                collection_run_id="run-c3",
                bundles=bundles,
                score_version=sv_draft,
                mode="daily",
                score_version_number=1,
            )
            assert imp.imported_count == 8

            conn.execute("SET LOCAL ROLE rocket_importer")
            activate_score_version_in_db(
                conn=conn,
                score_version=sv_approved,
                approval_report=approval_rep,
                mode="daily",
                version_number=1,
            )

            # Dry-run preview returns 7 questions without publishing
            conn.execute("SET LOCAL ROLE rocket_importer")
            preview = assemble_and_publish_daily_puzzle(
                conn=conn,
                puzzle_date="2026-12-18",
                score_version=sv_approved,
                approval_report=approval_rep,
                staging_bundles=bundles,
                dry_run=True,
            )
            assert preview.status == "preview"
            assert len(preview.selected_questions) == 7

            # Publish atomically
            pub = assemble_and_publish_daily_puzzle(
                conn=conn,
                puzzle_date="2026-12-18",
                score_version=sv_approved,
                approval_report=approval_rep,
                staging_bundles=bundles,
                dry_run=False,
            )
            assert pub.status == "published"
            assert pub.daily_puzzle_id is not None
            assert len(pub.selected_questions) == 7

            # Repeated publication for same UTC date returns already_published
            pub_again = assemble_and_publish_daily_puzzle(
                conn=conn,
                puzzle_date="2026-12-18",
                score_version=sv_approved,
                approval_report=approval_rep,
                dry_run=False,
            )
            assert pub_again.status == "already_published"
            assert pub_again.daily_puzzle_id == pub.daily_puzzle_id

            # Inspect published puzzle
            inspected = inspect_published_daily_puzzle(conn=conn, puzzle_date="2026-12-18")
            assert inspected is not None
            assert inspected.status == "published"
            assert len(inspected.selected_questions) == 7

            # Commit so SET LOCAL ROLE resets to admin, then verify zero reservations & immutability triggers
            conn.commit()

            # Verify zero question_reservations created for daily puzzle
            res_count = conn.execute("SELECT count(*)::int FROM public.question_reservations").fetchone()
            assert res_count is not None and int(str(res_count[0])) == 0

            # Direct DB immutability trigger verification on published puzzle
            with pytest.raises(psycopg.errors.CheckViolation):
                conn.execute(
                    "UPDATE public.daily_puzzles SET puzzle_date = '2026-12-19' WHERE daily_puzzle_id = %s",
                    (pub.daily_puzzle_id,),
                )
            conn.rollback()

            with pytest.raises(psycopg.errors.CheckViolation):
                conn.execute(
                    "UPDATE public.daily_puzzles SET status = 'draft' WHERE daily_puzzle_id = %s",
                    (pub.daily_puzzle_id,),
                )
            conn.rollback()

            with pytest.raises(psycopg.errors.RestrictViolation):
                conn.execute(
                    "DELETE FROM public.puzzle_questions WHERE daily_puzzle_id = %s AND position = 1",
                    (pub.daily_puzzle_id,),
                )
            conn.rollback()

            # 1. UPDATE daily_puzzles SET score_version_id = another_valid_score_version_id
            other_sv_id = str(
                conn.execute(
                    """
                    INSERT INTO public.score_versions (mode, version_number, status, tier_config)
                    VALUES ('daily', 99, 'draft', '{"COMMON": 10}'::jsonb)
                    RETURNING score_version_id::text
                    """
                ).fetchone()[0]  # type: ignore[index]
            )
            conn.commit()
            with pytest.raises(psycopg.errors.CheckViolation):
                conn.execute(
                    "UPDATE public.daily_puzzles SET score_version_id = %s WHERE daily_puzzle_id = %s",
                    (other_sv_id, pub.daily_puzzle_id),
                )
            conn.rollback()

            # 2. INSERT an eighth puzzle_questions membership
            eighth_qid = pub.selected_questions[0].db_question_id
            with pytest.raises(psycopg.errors.CheckViolation):
                conn.execute(
                    """
                    INSERT INTO public.puzzle_questions (daily_puzzle_id, position, question_id, question_revision)
                    VALUES (%s, 8, %s, 1)
                    """,
                    (pub.daily_puzzle_id, eighth_qid),
                )
            conn.rollback()

            # 3. INSERT another membership into the published puzzle (valid position range)
            with pytest.raises(psycopg.errors.CheckViolation):
                conn.execute(
                    """
                    INSERT INTO public.puzzle_questions (daily_puzzle_id, position, question_id, question_revision)
                    VALUES (%s, 1, %s, 1)
                    """,
                    (pub.daily_puzzle_id, eighth_qid),
                )
            conn.rollback()

            # 4. UPDATE puzzle_questions SET position = another_position
            with pytest.raises(psycopg.errors.CheckViolation):
                conn.execute(
                    "UPDATE public.puzzle_questions SET position = 2 WHERE daily_puzzle_id = %s AND position = 1",
                    (pub.daily_puzzle_id,),
                )
            conn.rollback()

            # 5. UPDATE puzzle_questions SET question_id = another_question_id
            other_qid = pub.selected_questions[1].db_question_id
            with pytest.raises(psycopg.errors.CheckViolation):
                conn.execute(
                    "UPDATE public.puzzle_questions SET question_id = %s WHERE daily_puzzle_id = %s AND position = 1",
                    (other_qid, pub.daily_puzzle_id),
                )
            conn.rollback()

            # Verify original puzzle still has status='published' and exactly 7 memberships
            pq_cnt = conn.execute(
                "SELECT count(*)::int FROM public.puzzle_questions WHERE daily_puzzle_id = %s",
                (pub.daily_puzzle_id,),
            ).fetchone()
            assert pq_cnt is not None and int(str(pq_cnt[0])) == 7

            # Same-date concurrent publication across two independent connections
            def _publish_on_new_conn(target_d: str) -> str:
                with psycopg.connect("postgresql://supabase_admin:postgres@127.0.0.1:54322/rocket_test") as c2:
                    c2.execute("SET LOCAL ROLE rocket_importer")
                    rep = assemble_and_publish_daily_puzzle(
                        conn=c2,
                        puzzle_date=target_d,
                        score_version=sv_approved,
                        approval_report=approval_rep,
                        dry_run=False,
                    )
                    if rep.status == "published":
                        c2.commit()
                    else:
                        c2.rollback()
                    return rep.status

            with ThreadPoolExecutor(max_workers=2) as ex:
                f1 = ex.submit(_publish_on_new_conn, "2026-12-19")
                f2 = ex.submit(_publish_on_new_conn, "2026-12-19")
                statuses = sorted([f1.result(), f2.result()])
            assert statuses == ["already_published", "published"]

            # Different-date concurrent publication succeeds for both dates
            with ThreadPoolExecutor(max_workers=2) as ex:
                d1 = ex.submit(_publish_on_new_conn, "2026-12-20")
                d2 = ex.submit(_publish_on_new_conn, "2026-12-21")
                assert sorted([d1.result(), d2.result()]) == ["published", "published"]
        finally:
            conn.rollback()
            conn.execute(
                """
                TRUNCATE TABLE
                  public.puzzle_questions,
                  public.daily_puzzles,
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
