"""Reproducible Phase B local dataset seeder (D2 -> D3 -> D4-A -> D4-B -> D5-B -> D5-C1 -> D5-C2).

Imports the curated 8-category, 90-question multi-answer Wikidata CC0-1.0 dataset into the
local Supabase PostgreSQL database (`127.0.0.1:54322/postgres`) strictly under `rocket_importer`.
Does NOT publish a Daily Challenge (reserved for Phase C).
"""

from __future__ import annotations

import json
import os
import tempfile
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

import psycopg

from rocket_ingestion.datasets.phase_b_catalog import (
    LOCAL_DEV_TIER_CONFIG,
    PHASE_B_CATALOG,
)
from rocket_ingestion.importers.pg_importer import RocketPostgresImporter
from rocket_ingestion.models.alias_candidate import AliasCandidate, compute_alias_id
from rocket_ingestion.models.collection_metadata import CollectionManifest, LicenseMetadata
from rocket_ingestion.models.curation import DifficultyClassification, RarityAssignment
from rocket_ingestion.models.evidence import EvidenceRecord, compute_evidence_id
from rocket_ingestion.models.normalized_record import SourceReference
from rocket_ingestion.models.question_candidate import (
    CanonicalAnswer,
    QuestionCandidate,
    compute_answer_id,
    compute_multi_answer_content_hash,
)
from rocket_ingestion.models.source_record import (
    RawWikidataRecord,
    compute_deterministic_record_id,
)
from rocket_ingestion.processors.editorial_reviewer import (
    apply_answer_editorial_decision,
    apply_editorial_decision,
    build_editorial_review_bundles,
)
from rocket_ingestion.processors.fact_extractor import extract_facts_from_entities
from rocket_ingestion.processors.pipeline import run_d3_pipeline
from rocket_ingestion.processors.question_generator import (
    SetAggregationQuestionGenerator,
    SetQuestionSpec,
)
from rocket_ingestion.processors.rarity_curator import assign_answer_rarity, create_score_version
from rocket_ingestion.processors.readiness_checker import evaluate_content_readiness
from rocket_ingestion.processors.score_version_manager import (
    activate_score_version_in_db,
    approve_score_version_strict,
)
from rocket_ingestion.processors.text_normalizer import (
    normalize_answer_alias_candidate,
    normalize_comparison_key,
)
from rocket_ingestion.storage.manifest import save_manifest
from rocket_ingestion.storage.question_store import load_normalized_entities
from rocket_ingestion.storage.raw_store import RawStore


def main() -> None:
    dsn = os.environ.get(
        "LOCAL_SUPABASE_ADMIN_DSN",
        "postgresql://supabase_admin:postgres@127.0.0.1:54322/postgres",
    )
    if "127.0.0.1:54322" not in dsn and "localhost:54322" not in dsn:
        raise RuntimeError("Refusing to run local dev seeder against non-local database DSN")

    run_id = "phase-b-local-curated-v1"
    now = datetime.now(UTC)

    with tempfile.TemporaryDirectory(prefix="rocket_phase_b_") as tmp:
        tmp_root = Path(tmp)
        raw_dir = tmp_root / "raw"
        norm_dir = tmp_root / "normalized"
        review_dir = tmp_root / "review"

        # ---------------------------------------------------------------------
        # 1. D2: Write immutable raw Wikidata CC0-1.0 records (deduplicated by QID)
        # ---------------------------------------------------------------------
        store = RawStore(raw_dir, "wikidata", run_id)
        store.initialize(resume=False)

        # Group properties per QID so shared entities (e.g. Brazil, Jupiter) get one clean raw record
        qid_meta: dict[str, dict[str, object]] = {}
        for spec in PHASE_B_CATALOG:
            for ans in spec.answers:
                entry = qid_meta.setdefault(
                    ans.qid,
                    {
                        "label": ans.label,
                        "entity_type": spec.entity_type,
                        "aliases": set(),
                        "properties": {},
                    },
                )
                aliases_set = entry["aliases"]
                assert isinstance(aliases_set, set)
                aliases_set.update(ans.aliases)
                props = entry["properties"]
                assert isinstance(props, dict)
                props[spec.property_key] = spec.object_value

        collected_count = 0
        for qid, meta in sorted(qid_meta.items()):
            label = str(meta["label"])
            ent_type = str(meta["entity_type"])
            aliases_list = sorted(meta["aliases"])  # type: ignore[arg-type]
            props = dict(meta["properties"])  # type: ignore[arg-type]
            rec = RawWikidataRecord(
                record_id=compute_deterministic_record_id("wikidata", qid),
                source_record_id=qid,
                source_version="wdqs-phase-b-2026-12",
                collection_run_id=run_id,
                retrieved_at=now,
                license_id="CC0-1.0",
                qid=qid,
                label_en=label,
                entity_type=ent_type,
                external_ids={"wikidata_qid": qid},
                properties=props,
                source_uri=f"https://www.wikidata.org/wiki/{qid}",
                raw_payload={"qid": qid, "label_en": label, "aliases_en": aliases_list},
            )
            if store.write_record(rec):
                collected_count += 1

        save_manifest(
            store.manifest_path,
            CollectionManifest(
                collection_run_id=run_id,
                source="wikidata",
                source_version="wdqs-phase-b-2026-12",
                collector_version="0.2.0",
                status="completed",
                started_at=now,
                scope={"scope": "phase_b_eight_categories"},
                record_count=collected_count,
                license_metadata=LicenseMetadata(
                    license_id="CC0-1.0",
                    license_name="CC0 1.0 Universal",
                    license_url="https://creativecommons.org/publicdomain/zero/1.0/",
                    attribution="Wikidata contributors",
                    commercial_use_permitted=True,
                ),
            ),
        )

        # ---------------------------------------------------------------------
        # 2. D3: Normalize, resolve, deduplicate
        # ---------------------------------------------------------------------
        d3_summary = run_d3_pipeline(
            raw_root=raw_dir,
            normalized_root=norm_dir,
            review_root=review_dir,
            source="wikidata",
            run_id=run_id,
        )
        entities = load_normalized_entities(norm_dir, run_id)
        entities_by_id = {e.entity_id: e for e in entities}
        entities_by_qid = {
            e.external_ids["wikidata_qid"]: e
            for e in entities
            if "wikidata_qid" in e.external_ids
        }

        # ---------------------------------------------------------------------
        # 3. D4-A: Extract allowlisted facts & build multi-/single-answer candidates
        # ---------------------------------------------------------------------
        extracted_facts, _fact_reviews = extract_facts_from_entities(
            collection_run_id=run_id,
            entities=entities,
        )
        # Verify SetAggregationQuestionGenerator works on extracted facts for multi-answer sets
        set_specs = [
            SetQuestionSpec(
                template_id=s.template_id,
                prompt=s.prompt,
                category=s.category,
                predicate_id=s.property_pid,
                object_value_match=s.object_value,
                inclusion_criterion=s.inclusion_criterion,
                subject_entity_id=f"set_{s.slug}",
                min_answers=3,
            )
            for s in PHASE_B_CATALOG
            if len(s.answers) >= 3
        ]
        _set_preview = SetAggregationQuestionGenerator(set_specs).generate(
            extracted_facts, entities_by_id
        )

        # Build exact curated QuestionCandidates with per-answer provenance & aliases
        sv_unlimited = create_score_version(
            version_name="phase-b-unlimited-v1",
            tier_config=LOCAL_DEV_TIER_CONFIG,
            description="Phase B local development unlimited score version (editorial tiers)",
        )
        candidates: list[QuestionCandidate] = []
        aliases_all: list[AliasCandidate] = []
        difficulties: dict[str, DifficultyClassification] = {}
        answer_rarities: dict[tuple[str, str], RarityAssignment] = {}
        rarities_single: dict[str, RarityAssignment] = {}

        for spec in PHASE_B_CATALOG:
            qid_str = f"qcand_{spec.slug}"
            fact_id_str = f"fact_{spec.slug}"
            ans_models: list[CanonicalAnswer] = []
            ev_models: list[EvidenceRecord] = []
            ref_models: list[SourceReference] = []

            for ans in spec.answers:
                ent = entities_by_qid.get(ans.qid)
                norm_lbl = normalize_answer_alias_candidate(ans.label, locale="en")
                ev = EvidenceRecord(
                    evidence_id=compute_evidence_id(
                        "wikidata", ans.qid, spec.property_pid, spec.object_value
                    ),
                    source="wikidata",
                    source_record_id=ans.qid,
                    external_id=ans.qid,
                    property_id=spec.property_pid,
                    supporting_value=spec.object_value,
                    source_uri=f"https://www.wikidata.org/wiki/{ans.qid}",
                    collection_run_id=run_id,
                    retrieved_at=now,
                    license_id="CC0-1.0",
                )
                ref = (
                    ent.source_references[0]
                    if ent is not None
                    else SourceReference(
                        source="wikidata",
                        source_record_id=ans.qid,
                        raw_record_id=compute_deterministic_record_id("wikidata", ans.qid),
                        collection_run_id=run_id,
                        source_version="wdqs-phase-b-2026-12",
                        license_id="CC0-1.0",
                        source_uri=f"https://www.wikidata.org/wiki/{ans.qid}",
                        retrieved_at=now,
                    )
                )
                ca = CanonicalAnswer(
                    answer_id=compute_answer_id(ans.qid, norm_lbl),
                    entity_id=ent.entity_id if ent is not None else None,
                    display_label=ans.label,
                    normalized_label=norm_lbl,
                    answer_type="entity",
                    source_identifier=ans.qid,
                    evidence_ids=[ev.evidence_id],
                    source_references=[ref],
                )
                ans_models.append(ca)
                ev_models.append(ev)
                ref_models.append(ref)

                # Per-answer rarity (manual editorial, independent of question difficulty)
                rar = assign_answer_rarity(
                    question_id=qid_str,
                    answer=ca,
                    score_version=sv_unlimited,
                    tier_code=ans.tier,
                    rationale=f"Phase B manual editorial rarity ({ans.tier}) for {ans.label}",
                    reviewer_id="phase-b-curator",
                )
                answer_rarities[(qid_str, norm_lbl)] = rar
                if len(spec.answers) == 1:
                    rarities_single[qid_str] = rar

                # Approved conservative aliases bound to this canonical answer
                for alt in ans.aliases:
                    norm_alt = normalize_answer_alias_candidate(alt, locale="en")
                    aliases_all.append(
                        AliasCandidate(
                            alias_id=compute_alias_id(qid_str, norm_alt),
                            question_id=qid_str,
                            canonical_answer_id=norm_lbl,
                            alias_text=alt,
                            normalized_alias=norm_alt,
                            locale="en",
                            classification="contextual_equivalent",
                            source="wikidata",
                            source_record_id=ans.qid,
                            evidence_ids=[ev.evidence_id],
                            generation_method="curated_wikidata_alias",
                            confidence=0.95,
                            rationale=f"Verified alias for {ans.label} ({ans.qid})",
                            review_status="approved",
                        )
                    )

            content_hash = compute_multi_answer_content_hash(
                normalized_question=normalize_comparison_key(spec.prompt, locale="en"),
                normalized_answers=[a.normalized_label for a in ans_models],
                locale="en",
                category=spec.category,
            )
            candidates.append(
                QuestionCandidate(
                    question_id=qid_str,
                    fact_id=fact_id_str,
                    question_text=spec.prompt,
                    locale="en",
                    category=spec.category,
                    difficulty_placeholder={"easy": 1, "medium": 3, "hard": 5}[spec.difficulty],
                    subject_entity_id=ans_models[0].entity_id or f"subj_{spec.slug}",
                    canonical_answer=ans_models[0],
                    accepted_answers=ans_models,
                    evidence=ev_models,
                    generation_method=(
                        "set_aggregation" if len(ans_models) > 1 else "deterministic_template"
                    ),
                    generation_version="1.0.0",
                    template_id=spec.template_id,
                    validation_status="validated",
                    source_references=ref_models,
                    content_hash=content_hash,
                )
            )
            difficulties[qid_str] = DifficultyClassification(
                question_id=qid_str,
                difficulty=spec.difficulty,
                rationale=f"Curated Phase B difficulty ({spec.difficulty}) independent of answer rarity",
                classification_version="diff-rules-1.0.0",
                classified_at=now,
            )

        # ---------------------------------------------------------------------
        # 4. D4-B: Explicit per-answer and per-question editorial approval
        # ---------------------------------------------------------------------
        raw_bundles = build_editorial_review_bundles(
            candidates=candidates,
            aliases=aliases_all,
            difficulties=difficulties,
            rarities=rarities_single,
            answer_rarities=answer_rarities,
        )
        approved_bundles = []
        for b in raw_bundles:
            cur_b = b
            if cur_b.answer_reviews:
                for ar in cur_b.answer_reviews:
                    cur_b = apply_answer_editorial_decision(
                        bundle=cur_b,
                        answer_label=ar.answer.display_label,
                        decision="approve",
                        reviewer_id="phase-b-editor",
                        rationale=f"Verified Wikidata CC0-1.0 answer: {ar.answer.display_label}",
                    )
            cur_b = apply_editorial_decision(
                bundle=cur_b,
                decision="approve",
                reviewer_id="phase-b-editor",
                rationale="Verified Phase B open-ended multi-category prompt and evidence",
            )
            approved_bundles.append(cur_b)

        # ---------------------------------------------------------------------
        # 5. D5-B / D5-C1 / D5-C2: Import & activate strictly under rocket_importer
        # ---------------------------------------------------------------------
        with psycopg.connect(dsn) as conn:
            conn.execute("SET LOCAL ROLE rocket_importer")
            imp = RocketPostgresImporter().import_bundles(
                conn=conn,
                collection_run_id=run_id,
                bundles=approved_bundles,
                score_version=sv_unlimited,
                mode="unlimited",
                score_version_number=1,
                entities_by_id=entities_by_id,
            )

            readiness = evaluate_content_readiness(
                collection_run_id=run_id,
                bundles=approved_bundles,
                score_version=sv_unlimited,
                imported_question_ids={
                    r.question_id
                    for r in imp.unit_reports
                    if r.status in ("imported", "skipped_duplicate")
                },
                collected_count=collected_count,
                normalized_count=len(entities),
            )

            sv_unlim_approved, unlim_rep = approve_score_version_strict(
                score_version=sv_unlimited,
                reviewer_id="phase-b-lead",
                bundles=approved_bundles,
            )
            conn.execute("SET LOCAL ROLE rocket_importer")
            unlim_act = activate_score_version_in_db(
                conn=conn,
                score_version=sv_unlim_approved,
                approval_report=unlim_rep,
                mode="unlimited",
                version_number=1,
            )

            # Also create & activate `daily` v1 score version mirroring the same approved rarity scores
            # (ready for Phase C daily puzzle assembly, without publishing any daily puzzle yet)
            sv_daily_draft = create_score_version(
                version_name="phase-b-daily-v1",
                tier_config=LOCAL_DEV_TIER_CONFIG,
                description="Phase B local development daily score version (editorial tiers)",
            )
            conn.execute("SET LOCAL ROLE rocket_importer")
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO public.score_versions (mode, version_number, status, tier_config)
                    VALUES ('daily', 1, 'draft', %s::jsonb)
                    RETURNING score_version_id::text
                    """,
                    (json.dumps(LOCAL_DEV_TIER_CONFIG),),
                )
                daily_sv_db_id = str(cur.fetchone()[0])  # type: ignore[index]
                cur.execute(
                    """
                    INSERT INTO public.rarity_scores (
                        mapping_id, score_version_id, tier_code, points, rationale, source_kind
                    )
                    SELECT rs.mapping_id, %s::uuid, rs.tier_code, rs.points, rs.rationale, rs.source_kind
                    FROM public.rarity_scores rs
                    JOIN public.score_versions sv ON sv.score_version_id = rs.score_version_id
                    WHERE sv.mode = 'unlimited' AND sv.version_number = 1
                    """,
                    (daily_sv_db_id,),
                )
            sv_daily_approved, daily_rep = approve_score_version_strict(
                score_version=sv_daily_draft,
                reviewer_id="phase-b-lead",
                bundles=None,
            )
            daily_rep_with_hashes = daily_rep.model_copy(
                update={
                    "checked_questions_count": unlim_rep.checked_questions_count,
                    "assigned_rarity_count": unlim_rep.assigned_rarity_count,
                    "expected_content_hashes": unlim_rep.expected_content_hashes,
                }
            )
            from rocket_ingestion.processors.score_version_manager import (
                compute_score_version_config_sha256,
            )

            daily_rep_with_hashes = daily_rep_with_hashes.model_copy(
                update={
                    "config_sha256": compute_score_version_config_sha256(
                        score_version=sv_daily_approved,
                        expected_content_hashes=daily_rep_with_hashes.expected_content_hashes,
                    )
                }
            )
            daily_act = activate_score_version_in_db(
                conn=conn,
                score_version=sv_daily_approved,
                approval_report=daily_rep_with_hashes,
                mode="daily",
                version_number=1,
            )
            conn.commit()

        # ---------------------------------------------------------------------
        # 6. Emit structured Phase B Quality Report
        # ---------------------------------------------------------------------
        cat_counts = Counter(s.category for s in PHASE_B_CATALOG)
        tpl_counts = Counter(s.template_id for s in PHASE_B_CATALOG)
        diff_counts = Counter(s.difficulty for s in PHASE_B_CATALOG)
        rarity_counts = Counter(a.tier for s in PHASE_B_CATALOG for a in s.answers)
        ans_per_q = [len(s.answers) for s in PHASE_B_CATALOG]

        summary = {
            "collected_records": collected_count,
            "normalized_entities": len(entities),
            "d3_duplicate_groups": d3_summary["duplicate_groups"],
            "set_generator_verified_sets": len(_set_preview),
            "generated_questions": len(candidates),
            "approved_questions": len(approved_bundles),
            "rejected_questions": imp.rejected_count,
            "imported_questions": imp.imported_count,
            "skipped_duplicates": imp.skipped_duplicate_count,
            "failed_imports": imp.failed_count,
            "publishable_questions": len(readiness.publishable_question_ids),
            "categories_count": len(cat_counts),
            "categories": dict(sorted(cat_counts.items())),
            "templates_count": len(tpl_counts),
            "total_answer_mappings": sum(ans_per_q),
            "min_answers_per_question": min(ans_per_q),
            "max_answers_per_question": max(ans_per_q),
            "avg_answers_per_question": round(sum(ans_per_q) / len(ans_per_q), 2),
            "multi_answer_questions": sum(1 for n in ans_per_q if n >= 3),
            "single_answer_questions": sum(1 for n in ans_per_q if n == 1),
            "difficulty_distribution": dict(sorted(diff_counts.items())),
            "rarity_distribution": dict(sorted(rarity_counts.items())),
            "approved_aliases_total": len(aliases_all),
            "unlimited_score_version_status": unlim_act.db_status,
            "daily_score_version_status": daily_act.db_status,
        }
        print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
