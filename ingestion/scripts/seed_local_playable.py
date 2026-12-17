"""Reproducible local development dataset seeder for Rocket.

Uses ONLY the approved D2 -> D3 -> D4-A -> D4-B -> D5-B -> D5-C1 -> D5-C2 -> D5-C3
ingestion, editorial approval, score-version activation, and daily puzzle publication
workflows against the local Supabase PostgreSQL database (`127.0.0.1:54322`).

Never targets hosted Supabase and never modifies published puzzles.
"""

from __future__ import annotations

import os
import tempfile
from datetime import UTC, datetime
from pathlib import Path

import psycopg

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

# Explicit local-development tier configuration (clearly labeled as local-dev, not production)
LOCAL_DEV_TIER_CONFIG: dict[str, int] = {
    "COMMON": 15,
    "UNCOMMON": 40,
    "RARE": 75,
}

# 28 distinct Wikidata country -> capital records for Unlimited Mode (4 full 7-question sessions)
UNLIMITED_COUNTRIES: list[tuple[str, str, str, str]] = [
    ("Q16", "Canada", "Ottawa", "COMMON"),
    ("Q17", "Japan", "Tokyo", "COMMON"),
    ("Q142", "France", "Paris", "COMMON"),
    ("Q183", "Germany", "Berlin", "COMMON"),
    ("Q38", "Italy", "Rome", "COMMON"),
    ("Q29", "Spain", "Madrid", "COMMON"),
    ("Q155", "Brazil", "Brasilia", "UNCOMMON"),
    ("Q408", "Australia", "Canberra", "UNCOMMON"),
    ("Q96", "Mexico", "Mexico City", "COMMON"),
    ("Q414", "Argentina", "Buenos Aires", "COMMON"),
    ("Q79", "Egypt", "Cairo", "COMMON"),
    ("Q114", "Kenya", "Nairobi", "UNCOMMON"),
    ("Q20", "Norway", "Oslo", "COMMON"),
    ("Q34", "Sweden", "Stockholm", "COMMON"),
    ("Q33", "Finland", "Helsinki", "UNCOMMON"),
    ("Q35", "Denmark", "Copenhagen", "COMMON"),
    ("Q36", "Poland", "Warsaw", "COMMON"),
    ("Q40", "Austria", "Vienna", "COMMON"),
    ("Q41", "Greece", "Athens", "COMMON"),
    ("Q45", "Portugal", "Lisbon", "COMMON"),
    ("Q27", "Ireland", "Dublin", "COMMON"),
    ("Q189", "Iceland", "Reykjavik", "RARE"),
    ("Q664", "New Zealand", "Wellington", "UNCOMMON"),
    ("Q298", "Chile", "Santiago", "UNCOMMON"),
    ("Q419", "Peru", "Lima", "UNCOMMON"),
    ("Q869", "Thailand", "Bangkok", "COMMON"),
    ("Q881", "Vietnam", "Hanoi", "UNCOMMON"),
    ("Q917", "Bhutan", "Thimphu", "RARE"),
]

# 10 distinct Wikidata country -> capital records for Daily Challenge (7 selected for today's UTC puzzle)
DAILY_COUNTRIES: list[tuple[str, str, str, str]] = [
    ("Q39", "Switzerland", "Bern", "UNCOMMON"),
    ("Q31", "Belgium", "Brussels", "COMMON"),
    ("Q55", "Netherlands", "Amsterdam", "COMMON"),
    ("Q213", "Czech Republic", "Prague", "COMMON"),
    ("Q28", "Hungary", "Budapest", "COMMON"),
    ("Q218", "Romania", "Bucharest", "UNCOMMON"),
    ("Q1028", "Morocco", "Rabat", "RARE"),
    ("Q739", "Colombia", "Bogota", "UNCOMMON"),
    ("Q833", "Malaysia", "Kuala Lumpur", "UNCOMMON"),
    ("Q928", "Philippines", "Manila", "COMMON"),
]


def _run_staged_import(
    *,
    conn: psycopg.Connection[tuple[object, ...]],
    tmp_root: Path,
    run_id: str,
    mode: str,
    version_name: str,
    records: list[tuple[str, str, str, str]],
) -> tuple[object, object, list[object]]:
    raw_dir = tmp_root / run_id / "raw"
    norm_dir = tmp_root / run_id / "normalized"
    facts_dir = tmp_root / run_id / "facts"
    questions_dir = tmp_root / run_id / "questions"
    curation_dir = tmp_root / run_id / "curation"
    sv_dir = tmp_root / run_id / "score_versions"
    review_dir = tmp_root / run_id / "review"

    now = datetime.now(UTC)
    store = RawStore(raw_dir, "wikidata", run_id)
    store.initialize(resume=False)

    tier_by_country: dict[str, str] = {}
    for qid, name, capital, tier in records:
        tier_by_country[name] = tier
        store.write_record(
            RawWikidataRecord(
                record_id=compute_deterministic_record_id("wikidata", qid),
                source_record_id=qid,
                source_version="wdqs-local-dev-2026-12",
                collection_run_id=run_id,
                retrieved_at=now,
                license_id="CC0-1.0",
                qid=qid,
                label_en=name,
                entity_type="Country",
                external_ids={"wikidata_qid": qid},
                properties={"capital": capital},
                source_uri=f"https://www.wikidata.org/wiki/{qid}",
                raw_payload={"qid": qid, "label_en": name, "capital": capital},
            )
        )

    save_manifest(
        store.manifest_path,
        CollectionManifest(
            collection_run_id=run_id,
            source="wikidata",
            source_version="wdqs-local-dev-2026-12",
            collector_version="0.1.0",
            status="completed",
            started_at=now,
            scope={"scope": f"local_dev_{mode}_countries"},
            record_count=len(records),
            license_metadata=LicenseMetadata(
                license_id="CC0-1.0",
                license_name="CC0 1.0 Universal",
                license_url="https://creativecommons.org/publicdomain/zero/1.0/",
                attribution="Wikidata contributors",
                commercial_use_permitted=True,
            ),
        ),
    )

    d3_summary = run_d3_pipeline(
        raw_root=raw_dir,
        normalized_root=norm_dir,
        review_root=review_dir,
        source="wikidata",
        run_id=run_id,
    )
    d4a_summary = run_d4a_pipeline(
        normalized_root=norm_dir,
        facts_root=facts_dir,
        questions_root=questions_dir,
        review_root=review_dir,
        run_id=run_id,
    )
    print(f"[{mode}] D3 entities={d3_summary['entity_count']} | D4-A validated={d4a_summary['validated_count']}")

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
        version_name=version_name,
        tier_config=LOCAL_DEV_TIER_CONFIG,
    )

    rarities = {}
    for c in candidates:
        tier = "COMMON"
        for country_name, assigned_tier in tier_by_country.items():
            if country_name in c.question_text:
                tier = assigned_tier
                break
        rarities[c.question_id] = assign_manual_rarity(
            question=c,
            score_version=sv_draft,
            tier_code=tier,
            rationale=f"Local development verification dataset ({tier})",
            reviewer_id="local-dev-curator",
        )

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
            reviewer_id="local-dev-curator",
            rationale="Verified factual country-capital prompt for local playable dataset",
        )
        for b in bundles
    ]

    # D5-B: Import strictly under rocket_importer
    conn.execute("SET LOCAL ROLE rocket_importer")
    imp = RocketPostgresImporter().import_bundles(
        conn=conn,
        collection_run_id=run_id,
        bundles=approved_bundles,
        score_version=sv_draft,
        mode=mode,  # type: ignore[arg-type]
        score_version_number=1,
        entities_by_id=entities_by_id,
    )
    print(
        f"[{mode}] D5-B total={imp.total_bundles} "
        f"imported={imp.imported_count} failed={imp.failed_count}"
    )

    # D5-C1: Readiness check
    readiness = evaluate_content_readiness(
        collection_run_id=run_id,
        bundles=approved_bundles,
        score_version=sv_draft,
        imported_question_ids={b.question_id for b in approved_bundles},
    )
    print(f"[{mode}] D5-C1 publishable={len(readiness.publishable_question_ids)}")

    # D5-C2: Strict approval & activation
    sv_approved, approval_rep = approve_score_version_strict(
        score_version=sv_draft,
        reviewer_id="local-dev-lead",
        bundles=approved_bundles,
        rarities=rarities,
    )
    conn.execute("SET LOCAL ROLE rocket_importer")
    act_rep = activate_score_version_in_db(
        conn=conn,
        score_version=sv_approved,
        approval_report=approval_rep,
        mode=mode,  # type: ignore[arg-type]
        version_number=1,
    )
    conn.commit()
    print(f"[{mode}] D5-C2 score_version db_status={act_rep.db_status} (id={act_rep.score_version_id})")
    return sv_approved, approval_rep, approved_bundles


def main() -> None:
    dsn = os.environ.get(
        "LOCAL_SUPABASE_ADMIN_DSN",
        "postgresql://supabase_admin:postgres@127.0.0.1:54322/postgres",
    )
    if "127.0.0.1:54322" not in dsn and "localhost:54322" not in dsn:
        raise RuntimeError("Refusing to run local dev seeder against non-local database DSN")

    with tempfile.TemporaryDirectory(prefix="rocket_local_seed_") as tmp:
        tmp_root = Path(tmp)
        with psycopg.connect(dsn) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT (now() AT TIME ZONE 'UTC')::date::text")
                utc_today = str(cur.fetchone()[0])  # type: ignore[index]

            # 1. Unlimited dataset (28 questions + active unlimited v1)
            _run_staged_import(
                conn=conn,
                tmp_root=tmp_root,
                run_id="local-dev-unlimited-seed",
                mode="unlimited",
                version_name="local-dev-unlimited-v1",
                records=UNLIMITED_COUNTRIES,
            )

            # 2. Daily dataset (10 questions + active daily v1)
            sv_daily, daily_approval, daily_bundles = _run_staged_import(
                conn=conn,
                tmp_root=tmp_root,
                run_id="local-dev-daily-seed",
                mode="daily",
                version_name="local-dev-daily-v1",
                records=DAILY_COUNTRIES,
            )

            # 3. D5-C3: Publish today's UTC Daily Challenge (if not already published)
            conn.execute("SET LOCAL ROLE rocket_importer")
            existing = inspect_published_daily_puzzle(conn=conn, puzzle_date=utc_today)
            if existing is not None:
                print(f"[daily] Puzzle for {utc_today} is already published ({existing.daily_puzzle_id}); leaving untouched.")
                conn.rollback()
            else:
                pub = assemble_and_publish_daily_puzzle(
                    conn=conn,
                    puzzle_date=utc_today,
                    score_version=sv_daily,  # type: ignore[arg-type]
                    approval_report=daily_approval,  # type: ignore[arg-type]
                    staging_bundles=daily_bundles,  # type: ignore[arg-type]
                )
                conn.commit()
                print(
                    f"[daily] D5-C3 published puzzle_date={utc_today} "
                    f"id={pub.daily_puzzle_id} questions={len(pub.selected_questions)}"
                )


if __name__ == "__main__":
    main()
