"""Reproducible Phase C local Daily Challenge publisher (D5-C3).

Publishes today's UTC 7-question Daily Challenge strictly under `rocket_importer`
using `assemble_and_publish_daily_puzzle`. Idempotent: never modifies an already
published puzzle.
"""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime

import psycopg

from rocket_ingestion.models.curation import ScoreVersionApprovalReport, ScoreVersionRecord
from rocket_ingestion.processors.daily_puzzle_publisher import assemble_and_publish_daily_puzzle
from rocket_ingestion.processors.score_version_manager import compute_score_version_config_sha256


def main() -> None:
    dsn = os.environ.get(
        "LOCAL_SUPABASE_ADMIN_DSN",
        "postgresql://supabase_admin:postgres@127.0.0.1:54322/postgres",
    )
    if "127.0.0.1:54322" not in dsn and "localhost:54322" not in dsn:
        raise RuntimeError("Refusing to publish against non-local database DSN")

    with psycopg.connect(dsn) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT (now() AT TIME ZONE 'UTC')::date::text")
            utc_today = str(cur.fetchone()[0])  # type: ignore[index]

            cur.execute(
                """
                SELECT score_version_id::text, version_number, tier_config
                FROM public.score_versions
                WHERE mode = 'daily' AND status = 'active'
                ORDER BY version_number DESC
                LIMIT 1
                """
            )
            sv_row = cur.fetchone()
            if sv_row is None:
                raise RuntimeError("No active daily score_version found in local postgres")
            db_sv_id, version_num, tier_cfg = str(sv_row[0]), int(str(sv_row[1])), dict(sv_row[2])

            cur.execute(
                """
                SELECT DISTINCT qr.content_hash
                FROM public.rarity_scores rs
                JOIN public.question_answers qa ON qa.mapping_id = rs.mapping_id
                JOIN public.question_revisions qr
                  ON qr.question_id = qa.question_id AND qr.revision = qa.question_revision
                WHERE rs.score_version_id = %s
                ORDER BY qr.content_hash
                """,
                (db_sv_id,),
            )
            hashes = [str(r[0]) for r in cur.fetchall()]

        now = datetime.now(UTC)
        sv_rec = ScoreVersionRecord(
            score_version_id=db_sv_id,
            version_name=f"phase-b-daily-v{version_num}",
            tier_config=tier_cfg,
            status="approved",
            created_at=now,
            approved_by="phase-c-publisher",
            approved_at=now,
        )
        cfg_sha = compute_score_version_config_sha256(
            score_version=sv_rec,
            expected_content_hashes=hashes,
        )
        approval_rep = ScoreVersionApprovalReport(
            score_version_id=db_sv_id,
            version_name=sv_rec.version_name,
            staging_status="approved",
            db_status="active",
            valid=True,
            checked_questions_count=len(hashes),
            expected_content_hashes=hashes,
            config_sha256=cfg_sha,
            approved_by="phase-c-publisher",
            approved_at=now,
        )

        conn.execute("SET LOCAL ROLE rocket_importer")
        pub = assemble_and_publish_daily_puzzle(
            conn=conn,
            puzzle_date=utc_today,
            score_version=sv_rec,
            approval_report=approval_rep,
            version_number=version_num,
        )
        conn.commit()

        # Verify idempotent same-date re-publication returns already_published
        conn.execute("SET LOCAL ROLE rocket_importer")
        re_pub = assemble_and_publish_daily_puzzle(
            conn=conn,
            puzzle_date=utc_today,
            score_version=sv_rec,
            approval_report=approval_rep,
            version_number=version_num,
        )
        conn.rollback()

        with conn.cursor() as cur:
            cur.execute("SELECT count(*)::int FROM public.question_reservations")
            res_count = int(str(cur.fetchone()[0]))  # type: ignore[index]

        output = {
            "publication": pub.model_dump(mode="json"),
            "idempotent_republish_status": re_pub.status,
            "unlimited_reservations_after_daily_publish": res_count,
        }
        print(json.dumps(output, indent=2))


if __name__ == "__main__":
    main()
