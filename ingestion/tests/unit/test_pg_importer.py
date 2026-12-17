from __future__ import annotations

from datetime import UTC, datetime

import psycopg
import pytest

from rocket_ingestion.importers.pg_importer import RocketPostgresImporter
from rocket_ingestion.models.alias_candidate import AliasCandidate
from rocket_ingestion.models.curation import (
    DifficultyClassification,
    EditorialReviewBundle,
    RarityAssignment,
    ScoreVersionRecord,
)
from rocket_ingestion.models.evidence import EvidenceRecord
from rocket_ingestion.models.normalized_record import SourceReference
from rocket_ingestion.models.question_candidate import CanonicalAnswer


def _db_reachable() -> bool:
    try:
        with psycopg.connect(
            "postgresql://supabase_admin:postgres@127.0.0.1:54322/rocket_test",
            connect_timeout=2,
        ):
            return True
    except psycopg.Error:
        return False


def _bundle(
    *,
    qid: str,
    prompt: str,
    answer: str,
    answer_qid: str,
    editorial_status: str = "approved",
) -> tuple[EditorialReviewBundle, ScoreVersionRecord]:
    now = datetime.now(UTC)
    ev = EvidenceRecord(
        evidence_id=f"ev_{qid}",
        source="wikidata",
        source_record_id=answer_qid,
        external_id=answer_qid,
        property_id="P36",
        supporting_value=answer,
        source_uri=f"https://www.wikidata.org/wiki/{answer_qid}",
        collection_run_id="run-pg",
        retrieved_at=now,
        license_id="CC0-1.0",
    )
    ref = SourceReference(
        source="wikidata",
        source_record_id=answer_qid,
        raw_record_id=f"raw_{qid}",
        collection_run_id="run-pg",
        source_version="wdqs-test-v1",
        license_id="CC0-1.0",
        source_uri=f"https://www.wikidata.org/wiki/{answer_qid}",
        retrieved_at=now,
    )
    sv = ScoreVersionRecord(
        score_version_id="sv_pg_0001",
        version_name="v1",
        tier_config={"COMMON": 10, "RARE": 60},
        status="draft",
        created_at=now,
    )
    b = EditorialReviewBundle(
        question_id=qid,
        question_text=prompt,
        locale="en",
        category="geography",
        canonical_answer=CanonicalAnswer(
            display_label=answer,
            normalized_label=answer.lower(),
            answer_type="entity",
            source_identifier=answer_qid,
            evidence_ids=[ev.evidence_id],
        ),
        evidence=[ev],
        accepted_aliases=[
            AliasCandidate(
                alias_id=f"al_{qid}",
                question_id=qid,
                canonical_answer_id=answer_qid,
                alias_text=f"{answer} City",
                normalized_alias=f"{answer.lower()} city",
                locale="en",
                classification="contextual_equivalent",
                source="wikidata",
                source_record_id=answer_qid,
                evidence_ids=[ev.evidence_id],
                generation_method="entity_alternative_label",
                confidence=0.8,
                rationale="Approved",
                review_status="approved",
            )
        ],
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
            canonical_answer_label=answer,
            score_version_id=sv.score_version_id,
            score_version_name=sv.version_name,
            tier_code="COMMON",
            points=10,
            rationale="Common capital",
            status="draft",
            assigned_at=now,
        ),
        source_references=[ref],
        validation_status="validated",
        editorial_status=editorial_status,  # type: ignore[arg-type]
    )
    return b, sv


@pytest.mark.skipif(not _db_reachable(), reason="Local Supabase PostgreSQL (127.0.0.1:54322) not reachable")
def test_pg_importer_refuses_non_importer_role() -> None:
    with psycopg.connect("postgresql://supabase_admin:postgres@127.0.0.1:54322/rocket_test") as conn:
        b, sv = _bundle(
            qid="q_role_001", prompt="What is the capital of Japan?", answer="Tokyo", answer_qid="Q1490"
        )
        with pytest.raises(PermissionError, match="rocket_importer"):
            RocketPostgresImporter().import_bundles(
                conn=conn,
                collection_run_id="run-pg",
                bundles=[b],
                score_version=sv,
            )


@pytest.mark.skipif(not _db_reachable(), reason="Local Supabase PostgreSQL (127.0.0.1:54322) not reachable")
def test_pg_importer_import_rerun_and_rollback_as_rocket_importer() -> None:
    with psycopg.connect("postgresql://supabase_admin:postgres@127.0.0.1:54322/rocket_test") as conn:
        try:
            conn.execute("SET LOCAL ROLE rocket_importer")
            b1, sv = _bundle(
                qid="q_pg_0001",
                prompt="What is the capital of Japan?",
                answer="Tokyo",
                answer_qid="Q1490",
            )
            b_unapproved, _ = _bundle(
                qid="q_pg_0002",
                prompt="What is the capital of France?",
                answer="Paris",
                answer_qid="Q90",
                editorial_status="pending_review",
            )

            # 1. Dry-run rolls back cleanly
            dry_manifest = RocketPostgresImporter().import_bundles(
                conn=conn,
                collection_run_id="run-pg",
                bundles=[b1, b_unapproved],
                score_version=sv,
                dry_run=True,
            )
            assert dry_manifest.role_used == "rocket_importer"
            assert dry_manifest.imported_count == 1
            assert dry_manifest.rejected_count == 1

            # 2. Import inside outer transaction (using savepoints, rolled back at test end)
            conn.execute("SET LOCAL ROLE rocket_importer")
            m1 = RocketPostgresImporter().import_bundles(
                conn=conn,
                collection_run_id="run-pg",
                bundles=[b1, b_unapproved],
                score_version=sv,
                dry_run=False,
            )
            # Note: import_bundles commits unless we wrap or test rerun; re-check DB state then clean up!
            assert m1.imported_count == 1
            assert m1.rejected_count == 1

            # 3. Safe rerun detects duplicate by content_hash
            conn.execute("SET LOCAL ROLE rocket_importer")
            m2 = RocketPostgresImporter().import_bundles(
                conn=conn,
                collection_run_id="run-pg",
                bundles=[b1],
                score_version=sv,
                dry_run=False,
            )
            assert m2.skipped_duplicate_count == 1
            assert m2.imported_count == 0
        finally:
            conn.rollback()
            # Clean up any committed test rows as admin so local DB remains clean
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


@pytest.mark.skipif(not _db_reachable(), reason="Local Supabase PostgreSQL (127.0.0.1:54322) not reachable")
def test_pg_importer_scoped_alias_promotion_preserves_preexisting_pending_aliases() -> None:
    with psycopg.connect("postgresql://supabase_admin:postgres@127.0.0.1:54322/rocket_test") as conn:
        try:
            # Seed an existing entity with a pre-existing 'pending' alias
            ent_id = str(
                conn.execute(
                    """
                    INSERT INTO public.entities (entity_type, canonical_label, locale, external_ids, status)
                    VALUES ('answer_entity', 'Tokyo', 'en', '{"wikidata_qid":"Q1490"}'::jsonb, 'active')
                    RETURNING entity_id::text
                    """
                ).fetchone()[0]  # type: ignore[index]
            )
            conn.execute(
                """
                INSERT INTO public.accepted_aliases (
                    entity_id, alias_text, normalized_alias, locale, alias_type, approval_status
                )
                VALUES (%s, 'Edo', 'edo', 'en', 'synonym', 'pending')
                """,
                (ent_id,),
            )
            conn.commit()

            # Import a bundle with an approved alias ('Tokyo City') + an empty-alias bundle
            b1, sv = _bundle(
                qid="q_alias_0001",
                prompt="What is the capital of Japan?",
                answer="Tokyo",
                answer_qid="Q1490",
            )
            b_empty_aliases = b1.model_copy(
                update={
                    "question_id": "q_alias_0002",
                    "question_text": "Which city serves as Japan's capital?",
                    "accepted_aliases": [],
                }
            )
            conn.execute("SET LOCAL ROLE rocket_importer")
            manifest = RocketPostgresImporter().import_bundles(
                conn=conn,
                collection_run_id="run-alias-scope",
                bundles=[b1, b_empty_aliases],
                score_version=sv,
            )
            assert manifest.imported_count == 2

            rows = conn.execute(
                """
                SELECT normalized_alias, approval_status
                FROM public.accepted_aliases
                WHERE entity_id = %s
                ORDER BY normalized_alias
                """,
                (ent_id,),
            ).fetchall()
            status_by_alias = {str(r[0]): str(r[1]) for r in rows}
            assert status_by_alias["edo"] == "pending"
            assert status_by_alias["tokyo city"] == "approved"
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
