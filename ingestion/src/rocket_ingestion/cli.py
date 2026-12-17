"""Command-line interface for Rocket Phase 4 D2 (collect) and D3 (normalize/resolve/deduplicate/process)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import psycopg

from rocket_ingestion.clients.http_client import RateLimitedHttpClient
from rocket_ingestion.collectors.wikidata import WikidataCollector
from rocket_ingestion.collectors.wordnet import WordNetCollector
from rocket_ingestion.config import IngestionSettings
from rocket_ingestion.importers.pg_importer import RocketPostgresImporter
from rocket_ingestion.logging_config import configure_logging
from rocket_ingestion.models.collection_metadata import CollectionRequest
from rocket_ingestion.models.curation import EditorialDecisionType
from rocket_ingestion.processors.alias_curator import generate_alias_candidates
from rocket_ingestion.processors.answer_validator import validate_question_candidates
from rocket_ingestion.processors.daily_puzzle_publisher import (
    assemble_and_publish_daily_puzzle,
    inspect_published_daily_puzzle,
)
from rocket_ingestion.processors.deduplicator import detect_and_merge_duplicates
from rocket_ingestion.processors.difficulty_classifier import classify_question_difficulty
from rocket_ingestion.processors.editorial_reviewer import (
    apply_editorial_decision,
    build_editorial_review_bundles,
)
from rocket_ingestion.processors.entity_resolver import EntityResolver
from rocket_ingestion.processors.fact_extractor import extract_facts_from_entities
from rocket_ingestion.processors.normalizer import normalize_raw_run
from rocket_ingestion.processors.pipeline import run_d3_pipeline
from rocket_ingestion.processors.quality_reporter import build_quality_report
from rocket_ingestion.processors.question_deduplicator import deduplicate_question_candidates
from rocket_ingestion.processors.question_generator import TemplateQuestionGenerator
from rocket_ingestion.processors.question_pipeline import run_d4a_pipeline
from rocket_ingestion.processors.rarity_curator import (
    assign_manual_rarity,
    create_score_version,
)
from rocket_ingestion.processors.readiness_checker import evaluate_content_readiness
from rocket_ingestion.processors.score_version_manager import (
    activate_score_version_in_db,
    approve_score_version_strict,
    validate_score_version_for_approval,
)
from rocket_ingestion.storage.curation_store import CurationStagingStore
from rocket_ingestion.storage.question_store import (
    QuestionStagingStore,
    load_normalized_entities,
)
from rocket_ingestion.storage.raw_store import atomic_write_json


def _infer_source_from_raw_dir(raw_root: Path, run_id: str) -> str:
    matches = [
        src
        for src in ("wikidata", "wordnet")
        if (raw_root / src / run_id / "manifest.json").is_file()
    ]
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        raise ValueError(
            f"Run ID {run_id!r} exists under multiple sources ({matches}); pass --source explicitly."
        )
    raise FileNotFoundError(
        f"No raw collection run {run_id!r} found under {raw_root}/wikidata or {raw_root}/wordnet."
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="rocket-ingestion",
        description="Rocket data ingestion CLI (D2 collection & D3 normalization/resolution)",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    # D2: collect
    collect_parser = subparsers.add_parser("collect", help="Run a source collector")
    collect_sub = collect_parser.add_subparsers(dest="source", required=True)

    for source_name in ("wikidata", "wordnet"):
        src_parser = collect_sub.add_parser(source_name, help=f"Collect from {source_name}")
        src_parser.add_argument("--output-dir", type=Path, default=None)
        src_parser.add_argument("--scope", type=str, default=None)
        src_parser.add_argument("--batch-size", type=int, default=None)
        src_parser.add_argument("--max-records", type=int, default=None)
        src_parser.add_argument("--timeout", type=float, default=None)
        src_parser.add_argument("--retries", type=int, default=None)
        src_parser.add_argument("--rate-limit", type=float, default=None)
        src_parser.add_argument("--run-id", type=str, default=None)
        src_parser.add_argument("--resume", action="store_true")
        src_parser.add_argument("--dry-run", action="store_true")
        if source_name == "wikidata":
            src_parser.add_argument("--custom-qid", type=str, default=None)
        if source_name == "wordnet":
            src_parser.add_argument("--wordnet-path", type=Path, default=None)

    # D3: normalize, resolve, deduplicate, process
    for cmd_name in ("normalize", "resolve", "deduplicate", "process"):
        p = subparsers.add_parser(cmd_name, help=f"Run D3 {cmd_name} stage")
        p.add_argument("--run-id", type=str, required=True)
        p.add_argument("--source", type=str, choices=["wikidata", "wordnet"], default=None)
        p.add_argument("--raw-dir", type=Path, default=None)
        p.add_argument("--normalized-dir", type=Path, default=Path("staging/normalized"))
        p.add_argument("--review-dir", type=Path, default=Path("staging/review"))
        p.add_argument("--limit", type=int, default=None)
        p.add_argument("--dry-run", action="store_true")

    # D4-A: extract-facts, generate-questions, validate-questions, build-question-candidates
    for cmd_name in (
        "extract-facts",
        "generate-questions",
        "validate-questions",
        "build-question-candidates",
    ):
        qp = subparsers.add_parser(cmd_name, help=f"Run D4-A {cmd_name} stage")
        qp.add_argument("--run-id", type=str, required=True)
        qp.add_argument("--normalized-dir", type=Path, default=Path("staging/normalized"))
        qp.add_argument("--facts-dir", type=Path, default=Path("staging/facts"))
        qp.add_argument("--questions-dir", type=Path, default=Path("staging/questions"))
        qp.add_argument("--review-dir", type=Path, default=Path("staging/review"))
        qp.add_argument("--limit", type=int, default=None)
        qp.add_argument("--dry-run", action="store_true")

    # D4-B: alias curation, difficulty, score versions, rarity, quality report, editorial review
    for cmd_name in (
        "generate-alias-candidates",
        "classify-difficulty",
        "quality-report",
        "export-editorial-review",
    ):
        cp = subparsers.add_parser(cmd_name, help=f"Run D4-B {cmd_name}")
        cp.add_argument("--run-id", type=str, required=True)
        cp.add_argument("--normalized-dir", type=Path, default=Path("staging/normalized"))
        cp.add_argument("--facts-dir", type=Path, default=Path("staging/facts"))
        cp.add_argument("--questions-dir", type=Path, default=Path("staging/questions"))
        cp.add_argument("--curation-dir", type=Path, default=Path("staging/curation"))
        cp.add_argument("--score-versions-dir", type=Path, default=Path("staging/score_versions"))
        cp.add_argument("--review-dir", type=Path, default=Path("staging/review"))

    sv_p = subparsers.add_parser("create-score-version", help="Create a draft staging score version")
    sv_p.add_argument("--name", type=str, required=True)
    sv_p.add_argument("--tier-config", type=str, default="{}")
    sv_p.add_argument("--description", type=str, default="")
    sv_p.add_argument("--score-versions-dir", type=Path, default=Path("staging/score_versions"))

    rar_p = subparsers.add_parser("assign-rarity", help="Assign manual rarity under a draft score version")
    rar_p.add_argument("--run-id", type=str, required=True)
    rar_p.add_argument("--score-version", type=str, required=True)
    rar_p.add_argument("--tier-code", type=str, default=None)
    rar_p.add_argument("--rationale", type=str, default="Manual editorial rarity assignment")
    rar_p.add_argument("--reviewer-id", type=str, default="editor-cli")
    rar_p.add_argument("--questions-dir", type=Path, default=Path("staging/questions"))
    rar_p.add_argument("--curation-dir", type=Path, default=Path("staging/curation"))
    rar_p.add_argument("--score-versions-dir", type=Path, default=Path("staging/score_versions"))
    rar_p.add_argument("--review-dir", type=Path, default=Path("staging/review"))

    rev_p = subparsers.add_parser("review-decision", help="Record editorial approve/reject/request_changes")
    rev_p.add_argument("--run-id", type=str, required=True)
    rev_p.add_argument("--candidate-id", type=str, required=True)
    rev_p.add_argument("--decision", type=str, choices=["approve", "reject", "request_changes"], required=True)
    rev_p.add_argument("--reviewer-id", type=str, default="editor-cli")
    rev_p.add_argument("--rationale", type=str, default="Reviewed by editor")
    rev_p.add_argument("--questions-dir", type=Path, default=Path("staging/questions"))
    rev_p.add_argument("--curation-dir", type=Path, default=Path("staging/curation"))
    rev_p.add_argument("--score-versions-dir", type=Path, default=Path("staging/score_versions"))
    rev_p.add_argument("--review-dir", type=Path, default=Path("staging/review"))

    # D5-B: import-db
    imp_p = subparsers.add_parser(
        "import-db",
        help="Import approved D4-B editorial bundles into PostgreSQL as rocket_importer",
    )
    imp_p.add_argument("--run-id", type=str, required=True)
    imp_p.add_argument("--score-version", type=str, required=True)
    imp_p.add_argument("--mode", type=str, choices=["unlimited", "daily"], default="unlimited")
    imp_p.add_argument("--version-number", type=int, default=1)
    imp_p.add_argument("--normalized-dir", type=Path, default=Path("staging/normalized"))
    imp_p.add_argument("--questions-dir", type=Path, default=Path("staging/questions"))
    imp_p.add_argument("--curation-dir", type=Path, default=Path("staging/curation"))
    imp_p.add_argument("--score-versions-dir", type=Path, default=Path("staging/score_versions"))
    imp_p.add_argument("--review-dir", type=Path, default=Path("staging/review"))
    imp_p.add_argument("--import-reports-dir", type=Path, default=Path("staging/imports"))
    imp_p.add_argument("--dry-run", action="store_true")
    imp_p.add_argument("--atomic-batch", action="store_true")

    # D5-C1: readiness-report, list-approved
    for cmd_name in ("readiness-report", "list-approved"):
        rp = subparsers.add_parser(cmd_name, help=f"Run D5-C1 {cmd_name}")
        rp.add_argument("--run-id", type=str, required=True)
        rp.add_argument("--score-version", type=str, default=None)
        rp.add_argument("--questions-dir", type=Path, default=Path("staging/questions"))
        rp.add_argument("--curation-dir", type=Path, default=Path("staging/curation"))
        rp.add_argument("--score-versions-dir", type=Path, default=Path("staging/score_versions"))
        rp.add_argument("--review-dir", type=Path, default=Path("staging/review"))

    # D5-C2: inspect-score-version, validate-score-version, approve-score-version, activate-score-version
    for cmd_name in (
        "inspect-score-version",
        "validate-score-version",
        "approve-score-version",
        "activate-score-version",
    ):
        svp = subparsers.add_parser(cmd_name, help=f"Run D5-C2 {cmd_name}")
        svp.add_argument("--name", type=str, required=True)
        svp.add_argument("--run-id", type=str, default=None)
        svp.add_argument("--reviewer-id", type=str, default="editor-cli")
        svp.add_argument("--mode", type=str, choices=["unlimited", "daily"], default="unlimited")
        svp.add_argument("--version-number", type=int, default=1)
        svp.add_argument("--questions-dir", type=Path, default=Path("staging/questions"))
        svp.add_argument("--curation-dir", type=Path, default=Path("staging/curation"))
        svp.add_argument("--score-versions-dir", type=Path, default=Path("staging/score_versions"))
        svp.add_argument("--review-dir", type=Path, default=Path("staging/review"))

    # D5-C3: assemble-daily-puzzle, inspect-daily-puzzle (+ preview-daily, validate-daily, publish-daily, inspect-daily)
    for d5c3_cmd in (
        "assemble-daily-puzzle",
        "preview-daily",
        "validate-daily",
        "publish-daily",
    ):
        adp = subparsers.add_parser(
            d5c3_cmd,
            help=f"Run D5-C3 {d5c3_cmd} for a UTC Daily Challenge",
        )
        adp.add_argument("--date", type=str, required=True, help="UTC date YYYY-MM-DD")
        adp.add_argument("--score-version", type=str, required=True)
        adp.add_argument("--version-number", type=int, default=1)
        adp.add_argument("--rules-version", type=str, default="v1")
        adp.add_argument("--run-id", type=str, default=None)
        adp.add_argument("--questions-dir", type=Path, default=Path("staging/questions"))
        adp.add_argument("--curation-dir", type=Path, default=Path("staging/curation"))
        adp.add_argument("--score-versions-dir", type=Path, default=Path("staging/score_versions"))
        adp.add_argument("--review-dir", type=Path, default=Path("staging/review"))
        adp.add_argument("--dry-run", action="store_true")

    for d5c3_insp in ("inspect-daily-puzzle", "inspect-daily"):
        idp = subparsers.add_parser(d5c3_insp, help="Inspect a published UTC Daily Challenge")
        idp.add_argument("--date", type=str, required=True, help="UTC date YYYY-MM-DD")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    settings = IngestionSettings()
    logger = configure_logging(settings.ingestion_log_level)

    if args.command == "collect" and args.source == "wikidata":
        request = CollectionRequest(
            collection_run_id=args.run_id,
            output_dir=args.output_dir or settings.ingestion_output_dir,
            scope=args.scope or "countries",
            batch_size=args.batch_size or settings.wikidata_batch_size,
            max_records=args.max_records or settings.wikidata_max_records,
            timeout_seconds=args.timeout or settings.wikidata_timeout_seconds,
            max_retries=args.retries if args.retries is not None else settings.wikidata_max_retries,
            rate_limit_seconds=(
                args.rate_limit
                if args.rate_limit is not None
                else settings.wikidata_rate_limit_seconds
            ),
            resume=args.resume,
            dry_run=args.dry_run,
            custom_instance_of_qid=args.custom_qid,
        )
        with RateLimitedHttpClient(
            user_agent=settings.wikidata_user_agent,
            timeout_seconds=request.timeout_seconds,
            max_retries=request.max_retries,
            min_interval_seconds=request.rate_limit_seconds,
            logger=logger,
        ) as http_client:
            collector = WikidataCollector(
                http_client=http_client,
                endpoint_url=settings.wikidata_endpoint_url,
                logger=logger,
            )
            result = collector.collect(request)
        print(json.dumps(result.model_dump(mode="json"), indent=2))
        return 0 if result.status in ("completed", "completed_with_errors", "dry_run") else 1

    if args.command == "collect" and args.source == "wordnet":
        request = CollectionRequest(
            collection_run_id=args.run_id,
            output_dir=args.output_dir or settings.ingestion_output_dir,
            scope=args.scope or "all",
            batch_size=args.batch_size or 50,
            max_records=args.max_records or 100,
            resume=args.resume,
            dry_run=args.dry_run,
            wordnet_path=args.wordnet_path or settings.wordnet_local_path,
        )
        wordnet_collector = WordNetCollector(logger=logger)
        result = wordnet_collector.collect(request)
        print(json.dumps(result.model_dump(mode="json"), indent=2))
        return 0 if result.status in ("completed", "completed_with_errors", "dry_run") else 1

    if args.command in (
        "extract-facts",
        "generate-questions",
        "validate-questions",
        "build-question-candidates",
    ):
        if args.command == "build-question-candidates":
            summary = run_d4a_pipeline(
                normalized_root=args.normalized_dir,
                facts_root=args.facts_dir,
                questions_root=args.questions_dir,
                review_root=args.review_dir,
                run_id=args.run_id,
                limit=args.limit,
                dry_run=args.dry_run,
            )
            print(json.dumps(summary, indent=2))
            return 0

        entities = load_normalized_entities(args.normalized_dir, args.run_id)
        if args.limit is not None:
            entities = entities[: args.limit]
        entities_by_id = {e.entity_id: e for e in entities}
        qstore = QuestionStagingStore(
            facts_root=args.facts_dir,
            questions_root=args.questions_dir,
            review_root=args.review_dir,
            collection_run_id=args.run_id,
        )

        if args.command == "extract-facts":
            facts, fact_reviews = extract_facts_from_entities(
                collection_run_id=args.run_id,
                entities=entities,
            )
            if not args.dry_run:
                qstore.write_facts(facts)
                qstore.write_review_items(fact_reviews)
            print(
                json.dumps(
                    {
                        "collection_run_id": args.run_id,
                        "facts_extracted": len(facts),
                        "review_items": len(fact_reviews),
                        "dry_run": args.dry_run,
                    },
                    indent=2,
                )
            )
            return 0

        facts, _ = extract_facts_from_entities(collection_run_id=args.run_id, entities=entities)
        facts_by_id = {f.fact_id: f for f in facts}
        generated = TemplateQuestionGenerator().generate(facts, entities_by_id)

        if args.command == "generate-questions":
            if not args.dry_run:
                qstore.write_candidates(generated)
            print(
                json.dumps(
                    {
                        "collection_run_id": args.run_id,
                        "candidates_generated": len(generated),
                        "dry_run": args.dry_run,
                    },
                    indent=2,
                )
            )
            return 0

        # validate-questions
        validated, val_reviews = validate_question_candidates(
            collection_run_id=args.run_id,
            candidates=generated,
            facts_by_id=facts_by_id,
            entities_by_id=entities_by_id,
        )
        deduped, dup_reviews = deduplicate_question_candidates(
            collection_run_id=args.run_id,
            candidates=validated,
        )
        all_reviews = [*val_reviews, *dup_reviews]
        if not args.dry_run:
            qstore.write_candidates(deduped)
            qstore.write_review_items(all_reviews)
        print(
            json.dumps(
                {
                    "collection_run_id": args.run_id,
                    "candidates_validated": len(deduped),
                    "validated": sum(1 for c in deduped if c.validation_status == "validated"),
                    "review_items": len(all_reviews),
                    "dry_run": args.dry_run,
                },
                indent=2,
            )
        )
        return 0

    if args.command == "create-score-version":
        tier_cfg = json.loads(args.tier_config)
        sv = create_score_version(
            version_name=args.name,
            tier_config=tier_cfg,
            description=args.description,
        )
        cstore = CurationStagingStore(
            questions_root=Path("staging/questions"),
            curation_root=Path("staging/curation"),
            score_versions_root=args.score_versions_dir,
            review_root=Path("staging/review"),
            collection_run_id="_global",
        )
        cstore.save_score_version(sv)
        print(json.dumps(sv.model_dump(mode="json"), indent=2))
        return 0

    if args.command in (
        "generate-alias-candidates",
        "classify-difficulty",
        "assign-rarity",
        "quality-report",
        "export-editorial-review",
        "review-decision",
    ):
        cstore = CurationStagingStore(
            questions_root=args.questions_dir,
            curation_root=args.curation_dir,
            score_versions_root=args.score_versions_dir,
            review_root=args.review_dir,
            collection_run_id=args.run_id,
        )
        candidates = cstore.load_candidates()

        if args.command == "generate-alias-candidates":
            entities = load_normalized_entities(args.normalized_dir, args.run_id)
            aliases = generate_alias_candidates(
                candidates=candidates,
                entities_by_id={e.entity_id: e for e in entities},
            )
            cstore.write_aliases(aliases)
            print(json.dumps({"collection_run_id": args.run_id, "alias_candidates": len(aliases)}, indent=2))
            return 0

        if args.command == "classify-difficulty":
            qstore = QuestionStagingStore(
                facts_root=args.facts_dir,
                questions_root=args.questions_dir,
                review_root=args.review_dir,
                collection_run_id=args.run_id,
            )
            facts_by_id = {f.fact_id: f for f in qstore.load_facts()}
            diffs = [
                classify_question_difficulty(question=c, fact=facts_by_id.get(c.fact_id))
                for c in candidates
            ]
            cstore.write_difficulties(diffs)
            print(json.dumps({"collection_run_id": args.run_id, "classified": len(diffs)}, indent=2))
            return 0

        if args.command == "assign-rarity":
            sv = cstore.load_score_version(args.score_version)
            existing_r = cstore.load_rarities()
            assignments = [
                assign_manual_rarity(
                    question=c,
                    score_version=sv,
                    tier_code=args.tier_code,
                    rationale=args.rationale,
                    reviewer_id=args.reviewer_id,
                    existing=existing_r.get(c.question_id),
                )
                for c in candidates
            ]
            cstore.write_rarities(assignments)
            print(json.dumps({"collection_run_id": args.run_id, "assigned": len(assignments)}, indent=2))
            return 0

        if args.command == "quality-report":
            quality_report = build_quality_report(
                collection_run_id=args.run_id,
                candidates=candidates,
                aliases=cstore.load_aliases(),
                difficulties=cstore.load_difficulties(),
                rarities=cstore.load_rarities(),
                review_items=cstore.load_question_reviews(),
            )
            cstore.write_quality_report(quality_report)
            print(json.dumps(quality_report.model_dump(mode="json"), indent=2))
            return 0

        if args.command == "export-editorial-review":
            bundles = build_editorial_review_bundles(
                candidates=candidates,
                aliases=cstore.load_aliases(),
                difficulties=cstore.load_difficulties(),
                rarities=cstore.load_rarities(),
                existing_bundles=cstore.load_editorial_bundles(),
            )
            cstore.write_editorial_bundles(bundles)
            print(json.dumps({"collection_run_id": args.run_id, "bundles_exported": len(bundles)}, indent=2))
            return 0

        # review-decision
        existing_bundles = cstore.load_editorial_bundles()
        if args.candidate_id not in existing_bundles:
            raise KeyError(f"Candidate {args.candidate_id!r} not found in editorial review bundles")
        decision_val: EditorialDecisionType = args.decision
        updated_bundle = apply_editorial_decision(
            bundle=existing_bundles[args.candidate_id],
            decision=decision_val,
            reviewer_id=args.reviewer_id,
            rationale=args.rationale,
        )
        existing_bundles[args.candidate_id] = updated_bundle
        cstore.write_editorial_bundles(list(existing_bundles.values()))
        print(json.dumps(updated_bundle.model_dump(mode="json"), indent=2))
        return 0

    if args.command == "import-db":
        if not settings.importer_database_url:
            raise ValueError(
                "IMPORTER_DATABASE_URL is required for import-db (must connect as rocket_importer)"
            )
        cstore = CurationStagingStore(
            questions_root=args.questions_dir,
            curation_root=args.curation_dir,
            score_versions_root=args.score_versions_dir,
            review_root=args.review_dir,
            collection_run_id=args.run_id,
        )
        bundles = list(cstore.load_editorial_bundles().values())
        sv = cstore.load_score_version(args.score_version)
        entities = load_normalized_entities(args.normalized_dir, args.run_id)
        with psycopg.connect(settings.importer_database_url) as conn:
            manifest = RocketPostgresImporter().import_bundles(
                conn=conn,
                collection_run_id=args.run_id,
                bundles=bundles,
                score_version=sv,
                mode=args.mode,
                score_version_number=args.version_number,
                entities_by_id={e.entity_id: e for e in entities},
                dry_run=args.dry_run,
                atomic_batch=args.atomic_batch,
            )
        report_path = args.import_reports_dir / args.run_id / f"{manifest.import_batch_id}.json"
        atomic_write_json(report_path, manifest.model_dump(mode="json"))
        print(json.dumps(manifest.model_dump(mode="json"), indent=2))
        return 0 if manifest.failed_count == 0 else 1

    if args.command in ("readiness-report", "list-approved"):
        cstore = CurationStagingStore(
            questions_root=args.questions_dir,
            curation_root=args.curation_dir,
            score_versions_root=args.score_versions_dir,
            review_root=args.review_dir,
            collection_run_id=args.run_id,
        )
        bundles = list(cstore.load_editorial_bundles().values())
        readiness_sv = cstore.load_score_version(args.score_version) if args.score_version else None
        readiness = evaluate_content_readiness(
            collection_run_id=args.run_id,
            bundles=bundles,
            score_version=readiness_sv,
        )
        if args.command == "readiness-report":
            atomic_write_json(
                cstore.curation_dir / "readiness_report.json",
                readiness.model_dump(mode="json"),
            )
            print(json.dumps(readiness.model_dump(mode="json"), indent=2))
            return 0

        approved_items = [
            {
                "question_id": b.question_id,
                "question_text": b.question_text,
                "canonical_answer": b.canonical_answer.display_label,
                "category": b.category,
                "difficulty": b.difficulty.difficulty if b.difficulty else None,
                "rarity_tier": b.rarity.tier_code if b.rarity else None,
                "publishable": b.question_id in readiness.publishable_question_ids,
            }
            for b in bundles
            if b.editorial_status == "approved"
        ]
        print(json.dumps({"collection_run_id": args.run_id, "approved": approved_items}, indent=2))
        return 0

    if args.command in (
        "inspect-score-version",
        "validate-score-version",
        "approve-score-version",
        "activate-score-version",
    ):
        cstore = CurationStagingStore(
            questions_root=args.questions_dir,
            curation_root=args.curation_dir,
            score_versions_root=args.score_versions_dir,
            review_root=args.review_dir,
            collection_run_id=args.run_id or "_global",
        )
        sv_rec = cstore.load_score_version(args.name)
        if args.command == "inspect-score-version":
            print(json.dumps(sv_rec.model_dump(mode="json"), indent=2))
            return 0

        sv_bundles = list(cstore.load_editorial_bundles().values()) if args.run_id else None
        rarities = cstore.load_rarities() if args.run_id else None

        if args.command == "validate-score-version":
            sv_report = validate_score_version_for_approval(
                score_version=sv_rec,
                bundles=sv_bundles,
                rarities=rarities,
            )
            print(json.dumps(sv_report.model_dump(mode="json"), indent=2))
            return 0 if sv_report.valid else 1

        if args.command == "approve-score-version":
            approved_sv, sv_report = approve_score_version_strict(
                score_version=sv_rec,
                reviewer_id=args.reviewer_id,
                bundles=sv_bundles,
                rarities=rarities,
            )
            cstore.save_score_version(approved_sv)
            atomic_write_json(
                cstore.score_versions_root / f"{args.name}.approval_report.json",
                sv_report.model_dump(mode="json"),
            )
            print(json.dumps(sv_report.model_dump(mode="json"), indent=2))
            return 0

        # activate-score-version
        if not settings.importer_database_url:
            raise ValueError("IMPORTER_DATABASE_URL is required for activate-score-version")
        report_file = cstore.score_versions_root / f"{args.name}.approval_report.json"
        if not report_file.is_file():
            raise FileNotFoundError(
                f"Approval report not found at {report_file}; run approve-score-version first"
            )
        from rocket_ingestion.models.curation import ScoreVersionApprovalReport

        loaded_report = ScoreVersionApprovalReport.model_validate(
            json.loads(report_file.read_text(encoding="utf-8"))
        )
        with psycopg.connect(settings.importer_database_url) as conn:
            act_report = activate_score_version_in_db(
                conn=conn,
                score_version=sv_rec,
                approval_report=loaded_report,
                mode=args.mode,
                version_number=args.version_number,
            )
            conn.commit()
        print(json.dumps(act_report.model_dump(mode="json"), indent=2))
        return 0

    if args.command in (
        "assemble-daily-puzzle",
        "preview-daily",
        "validate-daily",
        "publish-daily",
    ):
        if not settings.importer_database_url:
            raise ValueError(f"IMPORTER_DATABASE_URL is required for {args.command}")
        from rocket_ingestion.models.curation import ScoreVersionApprovalReport

        is_dry_run = bool(args.dry_run) or args.command in ("preview-daily", "validate-daily")
        cstore = CurationStagingStore(
            questions_root=args.questions_dir,
            curation_root=args.curation_dir,
            score_versions_root=args.score_versions_dir,
            review_root=args.review_dir,
            collection_run_id=args.run_id or "_global",
        )
        sv_rec = cstore.load_score_version(args.score_version)
        report_file = cstore.score_versions_root / f"{args.score_version}.approval_report.json"
        if not report_file.is_file():
            raise FileNotFoundError(f"Approval report not found: {report_file}")
        loaded_rep = ScoreVersionApprovalReport.model_validate(
            json.loads(report_file.read_text(encoding="utf-8"))
        )
        staging_bundles = list(cstore.load_editorial_bundles().values()) if args.run_id else None
        with psycopg.connect(settings.importer_database_url) as conn:
            dp_report = assemble_and_publish_daily_puzzle(
                conn=conn,
                puzzle_date=args.date,
                score_version=sv_rec,
                approval_report=loaded_rep,
                version_number=args.version_number,
                rules_version=args.rules_version,
                staging_bundles=staging_bundles,
                dry_run=is_dry_run,
            )
            if is_dry_run or dp_report.status in ("rejected", "already_published"):
                conn.rollback()
            else:
                conn.commit()
        print(json.dumps(dp_report.model_dump(mode="json"), indent=2))
        return 0 if dp_report.status in ("preview", "published", "already_published") else 1

    if args.command in ("inspect-daily-puzzle", "inspect-daily"):
        if not settings.importer_database_url:
            raise ValueError("IMPORTER_DATABASE_URL is required for inspect-daily-puzzle")
        with psycopg.connect(settings.importer_database_url) as conn:
            inspected = inspect_published_daily_puzzle(conn=conn, puzzle_date=args.date)
        if inspected is None:
            print(json.dumps({"puzzle_date": args.date, "status": "not_found"}, indent=2))
            return 1
        print(json.dumps(inspected.model_dump(mode="json"), indent=2))
        return 0

    raw_root: Path = args.raw_dir or settings.ingestion_output_dir
    source: str = args.source or _infer_source_from_raw_dir(raw_root, args.run_id)

    if args.command == "normalize":
        norm = normalize_raw_run(
            raw_root=raw_root,
            source=source,
            run_id=args.run_id,
            limit=args.limit,
        )
        print(
            json.dumps(
                {
                    "collection_run_id": args.run_id,
                    "source": source,
                    "entity_candidates": len(norm.entity_candidates),
                    "lexical_records": len(norm.lexical_records),
                    "invalid_records": len(norm.invalid_records),
                },
                indent=2,
            )
        )
        return 0

    if args.command == "resolve":
        norm = normalize_raw_run(raw_root=raw_root, source=source, run_id=args.run_id, limit=args.limit)
        resolved = EntityResolver().resolve_batch(norm.entity_candidates)
        print(
            json.dumps(
                {
                    "collection_run_id": args.run_id,
                    "source": source,
                    "resolved_entities": len(resolved.entities),
                    "decisions": len(resolved.decisions),
                },
                indent=2,
            )
        )
        return 0

    if args.command == "deduplicate":
        norm = normalize_raw_run(raw_root=raw_root, source=source, run_id=args.run_id, limit=args.limit)
        resolved = EntityResolver().resolve_batch(norm.entity_candidates)
        _, _, report = detect_and_merge_duplicates(
            collection_run_id=args.run_id,
            candidates=norm.entity_candidates,
            decisions=resolved.decisions,
            entities=resolved.entities,
            lexical_records=norm.lexical_records,
        )
        print(json.dumps(report.model_dump(mode="json"), indent=2))
        return 0

    if args.command == "process":
        summary = run_d3_pipeline(
            raw_root=raw_root,
            normalized_root=args.normalized_dir,
            review_root=args.review_dir,
            source=source,
            run_id=args.run_id,
            limit=args.limit,
            dry_run=args.dry_run,
        )
        print(json.dumps(summary, indent=2))
        return 0

    return 2


if __name__ == "__main__":
    sys.exit(main())
