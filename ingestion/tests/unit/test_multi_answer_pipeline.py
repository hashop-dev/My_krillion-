"""Unit and PostgreSQL integration tests for Phase A multi-answer ingestion & curation."""

from __future__ import annotations

from datetime import UTC, datetime

import psycopg
import pytest

from rocket_ingestion.importers.mapper import map_bundle_to_production_unit
from rocket_ingestion.importers.pg_importer import RocketPostgresImporter
from rocket_ingestion.models.alias_candidate import AliasCandidate, compute_alias_id
from rocket_ingestion.models.curation import (
    DifficultyClassification,
    EditorialReviewBundle,
    ScoreVersionRecord,
)
from rocket_ingestion.models.evidence import EvidenceRecord
from rocket_ingestion.models.normalized_record import SourceReference
from rocket_ingestion.models.question_candidate import (
    CanonicalAnswer,
    QuestionCandidate,
    compute_answer_id,
    compute_multi_answer_content_hash,
    compute_question_content_hash,
)
from rocket_ingestion.processors.editorial_reviewer import (
    apply_answer_editorial_decision,
    apply_editorial_decision,
    build_editorial_review_bundles,
)
from rocket_ingestion.processors.rarity_curator import assign_answer_rarity, create_score_version
from rocket_ingestion.processors.readiness_checker import evaluate_content_readiness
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


def _build_jupiter_moons_fixture(
    *,
    qid: str = "q_multi_jupiter_moons",
    approve_all_answers: bool = True,
    include_missing_rarity: bool = False,
) -> tuple[EditorialReviewBundle, ScoreVersionRecord]:
    now = datetime.now(UTC)
    sv = create_score_version(
        version_name="phase-a-multi-v1",
        tier_config={"COMMON": 15, "UNCOMMON": 40, "RARE": 75},
    )

    moon_specs = [
        ("Q3143", "Europa", "europa", "COMMON", ["Jupiter II", "Europa moon"]),
        ("Q3169", "Ganymede", "ganymede", "UNCOMMON", ["Jupiter III"]),
        ("Q3257", "Amalthea", "amalthea", "RARE", ["Jupiter V"]),
    ]

    answers: list[CanonicalAnswer] = []
    evidences: list[EvidenceRecord] = []
    refs: list[SourceReference] = []
    aliases: list[AliasCandidate] = []
    answer_rarities = {}

    for wd_qid, label, norm, tier, alt_labels in moon_specs:
        ev = EvidenceRecord(
            evidence_id=f"ev_{qid}_{wd_qid}",
            source="wikidata",
            source_record_id=wd_qid,
            external_id=wd_qid,
            property_id="P397",
            supporting_value="Jupiter",
            source_uri=f"https://www.wikidata.org/wiki/{wd_qid}",
            collection_run_id="run-phase-a",
            retrieved_at=now,
            license_id="CC0-1.0",
        )
        ref = SourceReference(
            source="wikidata",
            source_record_id=wd_qid,
            raw_record_id=f"raw_{wd_qid}",
            collection_run_id="run-phase-a",
            source_version="wdqs-phase-a",
            license_id="CC0-1.0",
            source_uri=f"https://www.wikidata.org/wiki/{wd_qid}",
            retrieved_at=now,
        )
        ans = CanonicalAnswer(
            answer_id=compute_answer_id(wd_qid, norm),
            display_label=label,
            normalized_label=norm,
            answer_type="entity",
            source_identifier=wd_qid,
            evidence_ids=[ev.evidence_id],
            source_references=[ref],
        )
        answers.append(ans)
        evidences.append(ev)
        refs.append(ref)

        for alt in alt_labels:
            aliases.append(
                AliasCandidate(
                    alias_id=compute_alias_id(qid, alt.lower()),
                    question_id=qid,
                    canonical_answer_id=norm,
                    alias_text=alt,
                    normalized_alias=alt.lower(),
                    locale="en",
                    classification="contextual_equivalent",
                    source="wikidata",
                    source_record_id=wd_qid,
                    evidence_ids=[ev.evidence_id],
                    generation_method="wikidata_alt_label",
                    confidence=0.9,
                    rationale="Verified astronomical designation",
                    review_status="approved",
                )
            )

        if not (include_missing_rarity and label == "Amalthea"):
            answer_rarities[(qid, norm)] = assign_answer_rarity(
                question_id=qid,
                answer=ans,
                score_version=sv,
                tier_code=tier,
                rationale=f"Manual editorial tier ({tier}) for {label}",
                reviewer_id="ed-phase-a",
            )

    content_hash = compute_multi_answer_content_hash(
        normalized_question="name a moon of jupiter",
        normalized_answers=[a.normalized_label for a in answers],
        locale="en",
        category="space",
    )
    cand = QuestionCandidate(
        question_id=qid,
        fact_id=f"fact_{qid}",
        question_text="Name a moon of Jupiter",
        locale="en",
        category="space",
        subject_entity_id="ent_jupiter",
        canonical_answer=answers[0],
        accepted_answers=answers,
        evidence=evidences,
        generation_method="set_aggregation",
        generation_version="1.0.0",
        template_id="tpl_planet_moons_v1",
        validation_status="validated",
        source_references=refs,
        content_hash=content_hash,
    )
    diff = DifficultyClassification(
        question_id=qid,
        difficulty="medium",
        rationale="Multiple moons exist; recalling specific Jovian moons is medium difficulty.",
        classification_version="diff-rules-1.0.0",
        classified_at=now,
    )
    bundle = build_editorial_review_bundles(
        candidates=[cand],
        aliases=aliases,
        difficulties={qid: diff},
        rarities={},
        answer_rarities=answer_rarities,
    )[0]

    if approve_all_answers:
        for ans in answers:
            bundle = apply_answer_editorial_decision(
                bundle=bundle,
                answer_label=ans.display_label,
                decision="approve",
                reviewer_id="ed-phase-a",
                rationale=f"Verified Jovian moon {ans.display_label}",
            )

    return bundle, sv


def test_single_answer_backward_compatibility_hash_and_model() -> None:
    single_hash = compute_question_content_hash(
        normalized_question="what is the capital of japan",
        normalized_answer="tokyo",
        locale="en",
        category="geography",
    )
    multi_single_hash = compute_multi_answer_content_hash(
        normalized_question="what is the capital of japan",
        normalized_answers=["tokyo"],
        locale="en",
        category="geography",
    )
    assert single_hash == multi_single_hash

    now = datetime.now(UTC)
    ev = EvidenceRecord(
        evidence_id="ev_single_compat",
        source="wikidata",
        source_record_id="Q17",
        external_id="Q17",
        property_id="P36",
        supporting_value="Tokyo",
        collection_run_id="run-compat",
        retrieved_at=now,
        license_id="CC0-1.0",
    )
    ref = SourceReference(
        source="wikidata",
        source_record_id="Q17",
        raw_record_id="raw_q17",
        collection_run_id="run-compat",
        source_version="wdqs-1",
        license_id="CC0-1.0",
        retrieved_at=now,
    )
    cand = QuestionCandidate(
        question_id="q_single_compat",
        fact_id="fact_single_compat",
        question_text="What is the capital of Japan?",
        locale="en",
        category="geography",
        subject_entity_id="ent_jp",
        canonical_answer=CanonicalAnswer(
            display_label="Tokyo",
            normalized_label="tokyo",
            source_identifier="Q17",
            evidence_ids=[ev.evidence_id],
        ),
        evidence=[ev],
        generation_method="deterministic_template",
        generation_version="1.0.0",
        template_id="tpl_country_capital_v1",
        validation_status="validated",
        source_references=[ref],
        content_hash=single_hash,
    )
    assert len(cand.accepted_answers) == 1
    assert cand.accepted_answers[0].display_label == "Tokyo"


def test_duplicate_canonical_answer_rejected_in_candidate() -> None:
    now = datetime.now(UTC)
    ev = EvidenceRecord(
        evidence_id="ev_dup_001",
        source="wikidata",
        source_record_id="Q3143",
        external_id="Q3143",
        property_id="P397",
        supporting_value="Jupiter",
        collection_run_id="run-dup",
        retrieved_at=now,
        license_id="CC0-1.0",
    )
    ref = SourceReference(
        source="wikidata",
        source_record_id="Q3143",
        raw_record_id="raw_dup",
        collection_run_id="run-dup",
        source_version="wdqs-1",
        license_id="CC0-1.0",
        retrieved_at=now,
    )
    ans1 = CanonicalAnswer(
        display_label="Europa",
        normalized_label="europa",
        source_identifier="Q3143",
        evidence_ids=[ev.evidence_id],
    )
    ans2 = CanonicalAnswer(
        display_label="EUROPA",
        normalized_label="europa",
        source_identifier="Q3143",
        evidence_ids=[ev.evidence_id],
    )
    with pytest.raises(ValueError, match="Duplicate canonical answer"):
        QuestionCandidate(
            question_id="q_dup_answers",
            fact_id="fact_dup",
            question_text="Name a moon of Jupiter",
            locale="en",
            category="space",
            subject_entity_id="ent_jup",
            canonical_answer=ans1,
            accepted_answers=[ans1, ans2],
            evidence=[ev],
            generation_method="set_aggregation",
            generation_version="1.0.0",
            template_id="tpl_moons",
            validation_status="validated",
            source_references=[ref],
            content_hash="a" * 64,
        )


def test_multi_answer_editorial_approval_guards_and_mapper() -> None:
    # 1. Pending answers block question approval
    bundle_pending, _sv = _build_jupiter_moons_fixture(approve_all_answers=False)
    with pytest.raises(ValueError, match="pending editorial review"):
        apply_editorial_decision(
            bundle=bundle_pending,
            decision="approve",
            reviewer_id="ed-1",
            rationale="Attempt premature approval",
        )

    # 2. Missing per-answer rarity blocks question approval AND mapper
    bundle_no_rar, sv_no_rar = _build_jupiter_moons_fixture(
        approve_all_answers=True, include_missing_rarity=True
    )
    with pytest.raises(ValueError, match="missing a resolved rarity assignment"):
        apply_editorial_decision(
            bundle=bundle_no_rar,
            decision="approve",
            reviewer_id="ed-1",
            rationale="Attempt approval with missing rarity",
        )

    forced_approved = bundle_no_rar.model_copy(update={"editorial_status": "approved"})
    unit, err = map_bundle_to_production_unit(
        bundle=forced_approved,
        score_version=sv_no_rar,
        mode="unlimited",
        version_number=1,
    )
    assert unit is None
    assert err is not None
    assert err.status == "rejected_incomplete"
    assert "Amalthea" in err.reason

    # 3. Explicitly rejecting one answer excludes it from import while importing approved ones
    bundle_ok, sv_ok = _build_jupiter_moons_fixture(approve_all_answers=True)
    bundle_partial = apply_answer_editorial_decision(
        bundle=bundle_ok,
        answer_label="Amalthea",
        decision="reject",
        reviewer_id="ed-1",
        rationale="Excluded for this staging batch",
    )
    approved_partial = apply_editorial_decision(
        bundle=bundle_partial,
        decision="approve",
        reviewer_id="ed-1",
        rationale="Approved with 2 answers",
    )
    unit_p, err_p = map_bundle_to_production_unit(
        bundle=approved_partial,
        score_version=sv_ok,
        mode="unlimited",
        version_number=1,
    )
    assert err_p is None
    assert unit_p is not None
    assert len(unit_p.answers) == 2
    assert {a.entity.canonical_label: a.points for a in unit_p.answers} == {
        "Europa": 15,
        "Ganymede": 40,
    }
    # Europa preserves both of its approved aliases
    europa_ans = next(a for a in unit_p.answers if a.entity.canonical_label == "Europa")
    assert {al.normalized_alias for al in europa_ans.aliases} == {"jupiter ii", "europa moon"}

    # 4. Readiness checker verifies multi-answer bundles cleanly
    readiness = evaluate_content_readiness(
        collection_run_id="run-phase-a",
        bundles=[approved_partial],
        score_version=sv_ok,
        imported_question_ids={approved_partial.question_id},
    )
    assert readiness.publishable_question_ids == [approved_partial.question_id]
    assert readiness.blockers == []


@pytest.mark.skipif(not _db_reachable(), reason="Local Supabase PostgreSQL (127.0.0.1:54322) not reachable")
def test_pg_importer_multi_answer_rarity_aliases_idempotency_and_rollback() -> None:
    bundle_raw, sv = _build_jupiter_moons_fixture(
        qid="q_pg_multi_jupiter_99",
        approve_all_answers=True,
    )
    approved_bundle = apply_editorial_decision(
        bundle=bundle_raw,
        decision="approve",
        reviewer_id="ed-pg",
        rationale="Approved multi-answer Jovian moons question",
    )

    dsn = "postgresql://supabase_admin:postgres@127.0.0.1:54322/rocket_test"
    db_question_id: str | None = None
    db_sv_id: str | None = None

    with psycopg.connect(dsn) as conn:
        try:
            # 1. Atomic import as rocket_importer (using isolated score_version_number=99)
            conn.execute("SET LOCAL ROLE rocket_importer")
            manifest = RocketPostgresImporter().import_bundles(
                conn=conn,
                collection_run_id="run-phase-a-pg",
                bundles=[approved_bundle],
                score_version=sv,
                mode="unlimited",
                score_version_number=99,
            )
            assert manifest.imported_count == 1
            assert manifest.failed_count == 0
            rep = manifest.unit_reports[0]
            assert rep.details["answer_count"] == 3
            db_question_id = rep.db_question_id
            db_sv_id = rep.db_score_version_id
            assert db_question_id is not None
            assert db_sv_id is not None

            # Verify 3 distinct question_answers + 3 distinct rarity_scores belonging to 1 question
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT e.canonical_label, rs.tier_code, rs.points,
                           (SELECT count(*) FROM public.accepted_aliases aa
                            WHERE aa.entity_id = e.entity_id AND aa.approval_status = 'approved') AS alias_cnt
                    FROM public.question_answers qa
                    JOIN public.entities e ON e.entity_id = qa.entity_id
                    JOIN public.rarity_scores rs ON rs.mapping_id = qa.mapping_id
                    WHERE qa.question_id = %s AND rs.score_version_id = %s
                    ORDER BY rs.points ASC
                    """,
                    (db_question_id, db_sv_id),
                )
                rows = cur.fetchall()
            assert rows == [
                ("Europa", "COMMON", 15, 2),
                ("Ganymede", "UNCOMMON", 40, 1),
                ("Amalthea", "RARE", 75, 1),
            ]

            # 2. Idempotent re-import skips cleanly with zero duplicate rows
            conn.execute("SET LOCAL ROLE rocket_importer")
            reimport = RocketPostgresImporter().import_bundles(
                conn=conn,
                collection_run_id="run-phase-a-pg",
                bundles=[approved_bundle],
                score_version=sv,
                mode="unlimited",
                score_version_number=99,
            )
            assert reimport.imported_count == 0
            assert reimport.skipped_duplicate_count == 1

            # 3. Strict score-version approval verifies all 3 answer rarity assignments
            sv_approved, approval_rep = approve_score_version_strict(
                score_version=sv,
                reviewer_id="lead-phase-a",
                bundles=[approved_bundle],
            )
            assert approval_rep.valid is True
            assert approval_rep.checked_questions_count == 1
            assert approval_rep.assigned_rarity_count == 3

            # 4. Transaction rollback on atomic_batch failure leaves zero partial rows
            bad_bundle_raw, _ = _build_jupiter_moons_fixture(
                qid="q_pg_multi_rollback_99",
                approve_all_answers=True,
                include_missing_rarity=True,
            )
            bad_forced = bad_bundle_raw.model_copy(update={"editorial_status": "approved"})
            good_bundle_2_raw, _ = _build_jupiter_moons_fixture(
                qid="q_pg_multi_rollback_good_99",
                approve_all_answers=True,
            )
            good_bundle_2 = apply_editorial_decision(
                bundle=good_bundle_2_raw.model_copy(
                    update={"question_text": "Name one of Jupiter's natural satellites"}
                ),
                decision="approve",
                reviewer_id="ed-pg",
                rationale="Approved for rollback test",
            )
            conn.execute("SET LOCAL ROLE rocket_importer")
            rb_manifest = RocketPostgresImporter().import_bundles(
                conn=conn,
                collection_run_id="run-phase-a-rb",
                bundles=[good_bundle_2, bad_forced],
                score_version=sv,
                mode="unlimited",
                score_version_number=99,
                atomic_batch=True,
            )
            assert rb_manifest.imported_count == 0
            assert rb_manifest.rejected_count == 1
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT count(*) FROM public.question_revisions WHERE prompt = %s",
                    ("Name one of Jupiter's natural satellites",),
                )
                assert cur.fetchone() == (0,)

            # 5. Verify multi-answer activate_score_version_in_db succeeds with exact rar_count == 3
            conn.execute("SET LOCAL ROLE rocket_importer")
            activated = activate_score_version_in_db(
                conn=conn,
                score_version=sv_approved,
                approval_report=approval_rep,
                mode="unlimited",
                version_number=99,
            )
            assert activated.db_status == "active"
            assert activated.assigned_rarity_count == 3
            conn.commit()
        finally:
            conn.rollback()
            conn.execute(
                """
                TRUNCATE TABLE
                  public.puzzle_questions,
                  public.daily_puzzles,
                  public.rarity_scores,
                  public.score_versions,
                  public.accepted_aliases,
                  public.question_answers,
                  public.question_revisions,
                  public.questions,
                  public.entities,
                  public.data_sources
                CASCADE
                """
            )
            conn.commit()
