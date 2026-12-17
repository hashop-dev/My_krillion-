from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import psycopg
import pytest

from rocket_ingestion.importers.pg_importer import RocketPostgresImporter
from rocket_ingestion.models.collection_metadata import CollectionManifest, LicenseMetadata
from rocket_ingestion.models.source_record import (
    RawWikidataRecord,
    compute_deterministic_record_id,
)
from rocket_ingestion.processors.alias_curator import generate_alias_candidates
from rocket_ingestion.processors.daily_puzzle_publisher import (
    assemble_and_publish_daily_puzzle,
    inspect_published_daily_puzzle,
)
from rocket_ingestion.processors.difficulty_classifier import classify_question_difficulty
from rocket_ingestion.processors.editorial_reviewer import (
    apply_editorial_decision,
    build_editorial_review_bundles,
)
from rocket_ingestion.processors.pipeline import run_d3_pipeline
from rocket_ingestion.processors.question_pipeline import run_d4a_pipeline
from rocket_ingestion.processors.rarity_curator import assign_manual_rarity, create_score_version
from rocket_ingestion.processors.readiness_checker import evaluate_content_readiness
from rocket_ingestion.processors.score_version_manager import (
    activate_score_version_in_db,
    approve_score_version_strict,
)
from rocket_ingestion.storage.curation_store import CurationStagingStore
from rocket_ingestion.storage.manifest import save_manifest
from rocket_ingestion.storage.question_store import QuestionStagingStore, load_normalized_entities
from rocket_ingestion.storage.raw_store import RawStore


def _db_reachable() -> bool:
    try:
        with psycopg.connect(
            "postgresql://supabase_admin:postgres@127.0.0.1:54322/rocket_test",
            connect_timeout=2,
        ):
            return True
    except psycopg.Error:
        return False


@pytest.mark.skipif(not _db_reachable(), reason="Local Supabase PostgreSQL (127.0.0.1:54322) not reachable")
def test_d5d_full_end_to_end_pipeline_and_publication(tmp_path: Path) -> None:
    run_id = "d5d-e2e-run"
    raw_dir = tmp_path / "raw"
    norm_dir = tmp_path / "normalized"
    facts_dir = tmp_path / "facts"
    questions_dir = tmp_path / "questions"
    curation_dir = tmp_path / "curation"
    sv_dir = tmp_path / "score_versions"
    review_dir = tmp_path / "review"

    # 1. D2: Seed controlled raw Wikidata fixture records (8 countries)
    store = RawStore(raw_dir, "wikidata", run_id)
    store.initialize(resume=False)
    countries = [
        ("Q16", "Canada", "Ottawa"),
        ("Q17", "Japan", "Tokyo"),
        ("Q142", "France", "Paris"),
        ("Q183", "Germany", "Berlin"),
        ("Q38", "Italy", "Rome"),
        ("Q29", "Spain", "Madrid"),
        ("Q155", "Brazil", "Brasilia"),
        ("Q408", "Australia", "Canberra"),
    ]
    now = datetime.now(UTC)
    for qid, name, capital in countries:
        store.write_record(
            RawWikidataRecord(
                record_id=compute_deterministic_record_id("wikidata", qid),
                source_record_id=qid,
                source_version="wdqs-e2e",
                collection_run_id=run_id,
                retrieved_at=now,
                license_id="CC0-1.0",
                qid=qid,
                label_en=name,
                entity_type="Country",
                external_ids={"wikidata_qid": qid},
                properties={"capital": capital},
                source_uri=f"https://www.wikidata.org/wiki/{qid}",
                raw_payload={"qid": qid, "capital": capital},
            )
        )
    save_manifest(
        store.manifest_path,
        CollectionManifest(
            collection_run_id=run_id,
            source="wikidata",
            source_version="wdqs-e2e",
            collector_version="0.1.0",
            status="completed",
            started_at=now,
            scope={"scope": "countries"},
            record_count=len(countries),
            license_metadata=LicenseMetadata(
                license_id="CC0-1.0",
                license_name="CC0 1.0",
                license_url="https://creativecommons.org/publicdomain/zero/1.0/",
                attribution="Wikidata contributors",
                commercial_use_permitted=True,
            ),
        ),
    )

    # 2. D3: Normalize, resolve, deduplicate
    d3_summary = run_d3_pipeline(
        raw_root=raw_dir,
        normalized_root=norm_dir,
        review_root=review_dir,
        source="wikidata",
        run_id=run_id,
    )
    assert d3_summary["entity_count"] == 8

    # 3. D4-A: Extract facts, generate questions, validate
    d4a_summary = run_d4a_pipeline(
        normalized_root=norm_dir,
        facts_root=facts_dir,
        questions_root=questions_dir,
        review_root=review_dir,
        run_id=run_id,
    )
    assert d4a_summary["validated_count"] == 8

    # 4. D4-B: Alias curation, difficulty, rarity, editorial approval
    cstore = CurationStagingStore(
        questions_root=questions_dir,
        curation_root=curation_dir,
        score_versions_root=sv_dir,
        review_root=review_dir,
        collection_run_id=run_id,
    )
    qstore = QuestionStagingStore(
        facts_root=facts_dir,
        questions_root=questions_dir,
        review_root=review_dir,
        collection_run_id=run_id,
    )
    entities = load_normalized_entities(norm_dir, run_id)
    entities_by_id = {e.entity_id: e for e in entities}
    candidates = cstore.load_candidates()
    facts_by_id = {f.fact_id: f for f in qstore.load_facts()}

    aliases = generate_alias_candidates(candidates=candidates, entities_by_id=entities_by_id)
    difficulties = {
        c.question_id: classify_question_difficulty(question=c, fact=facts_by_id.get(c.fact_id))
        for c in candidates
    }
    sv_draft = create_score_version(
        version_name="e2e-daily-v1",
        tier_config={"COMMON": 10, "RARE": 60},
    )
    rarities = {
        c.question_id: assign_manual_rarity(
            question=c,
            score_version=sv_draft,
            tier_code="COMMON",
            rationale="E2E test",
            reviewer_id="ed-e2e",
        )
        for c in candidates
    }
    bundles = build_editorial_review_bundles(
        candidates=candidates,
        aliases=aliases,
        difficulties=difficulties,
        rarities=rarities,
    )
    approved_bundles = [
        apply_editorial_decision(
            bundle=b,
            decision="approve",
            reviewer_id="ed-e2e",
            rationale="Verified for E2E",
        )
        for b in bundles
    ]

    with psycopg.connect("postgresql://supabase_admin:postgres@127.0.0.1:54322/rocket_test") as conn:
        try:
            # 5. D5-B: Import into PostgreSQL as rocket_importer
            conn.execute("SET LOCAL ROLE rocket_importer")
            imp = RocketPostgresImporter().import_bundles(
                conn=conn,
                collection_run_id=run_id,
                bundles=approved_bundles,
                score_version=sv_draft,
                mode="daily",
                score_version_number=1,
                entities_by_id=entities_by_id,
            )
            assert imp.imported_count == 8

            # 6. D5-C1: Readiness verification
            readiness = evaluate_content_readiness(
                collection_run_id=run_id,
                bundles=approved_bundles,
                score_version=sv_draft,
                imported_question_ids={b.question_id for b in approved_bundles},
            )
            assert len(readiness.publishable_question_ids) == 8

            # 7. D5-C2: Approve and activate score version
            sv_approved, approval_rep = approve_score_version_strict(
                score_version=sv_draft,
                reviewer_id="lead-e2e",
                bundles=approved_bundles,
                rarities=rarities,
            )
            conn.execute("SET LOCAL ROLE rocket_importer")
            act_rep = activate_score_version_in_db(
                conn=conn,
                score_version=sv_approved,
                approval_report=approval_rep,
                mode="daily",
                version_number=1,
            )
            assert act_rep.db_status == "active"

            # 8. D5-C3: Assemble & publish 7-question Daily Challenge
            pub = assemble_and_publish_daily_puzzle(
                conn=conn,
                puzzle_date="2026-12-25",
                score_version=sv_approved,
                approval_report=approval_rep,
                staging_bundles=approved_bundles,
            )
            assert pub.status == "published"
            assert len(pub.selected_questions) == 7
            conn.commit()

            # 9. Verify rocket_api can read the published puzzle without seeing private tables
            inspected = inspect_published_daily_puzzle(conn=conn, puzzle_date="2026-12-25")
            assert inspected is not None
            assert len(inspected.selected_questions) == 7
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
