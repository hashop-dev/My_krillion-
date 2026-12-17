"""D4-A end-to-end orchestrator (extract facts -> generate -> validate -> deduplicate)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from rocket_ingestion.processors.answer_validator import validate_question_candidates
from rocket_ingestion.processors.fact_extractor import extract_facts_from_entities
from rocket_ingestion.processors.question_deduplicator import deduplicate_question_candidates
from rocket_ingestion.processors.question_generator import (
    QuestionGenerator,
    TemplateQuestionGenerator,
)
from rocket_ingestion.storage.question_store import (
    QuestionStagingStore,
    load_normalized_entities,
)


def run_d4a_pipeline(
    *,
    normalized_root: Path,
    facts_root: Path,
    questions_root: Path,
    review_root: Path,
    run_id: str,
    limit: int | None = None,
    dry_run: bool = False,
    generator: QuestionGenerator | None = None,
) -> dict[str, Any]:
    entities = load_normalized_entities(normalized_root, run_id)
    if limit is not None:
        entities = entities[:limit]

    entities_by_id = {e.entity_id: e for e in entities}
    facts, fact_reviews = extract_facts_from_entities(
        collection_run_id=run_id,
        entities=entities,
    )
    facts_by_id = {f.fact_id: f for f in facts}

    gen = generator or TemplateQuestionGenerator()
    raw_candidates = gen.generate(facts, entities_by_id)
    validated_candidates, val_reviews = validate_question_candidates(
        collection_run_id=run_id,
        candidates=raw_candidates,
        facts_by_id=facts_by_id,
        entities_by_id=entities_by_id,
    )
    final_candidates, dup_reviews = deduplicate_question_candidates(
        collection_run_id=run_id,
        candidates=validated_candidates,
    )

    all_reviews = [*fact_reviews, *val_reviews, *dup_reviews]

    if dry_run:
        return {
            "collection_run_id": run_id,
            "status": "dry_run",
            "facts_extracted": len(facts),
            "candidates_generated": len(final_candidates),
            "validated_count": sum(1 for c in final_candidates if c.validation_status == "validated"),
            "review_items": len(all_reviews),
        }

    store = QuestionStagingStore(
        facts_root=facts_root,
        questions_root=questions_root,
        review_root=review_root,
        collection_run_id=run_id,
    )
    store.write_facts(facts)
    store.write_candidates(final_candidates)
    store.write_review_items(all_reviews)

    return {
        "collection_run_id": run_id,
        "status": "completed",
        "facts_extracted": len(facts),
        "candidates_generated": len(final_candidates),
        "validated_count": sum(1 for c in final_candidates if c.validation_status == "validated"),
        "needs_review_count": sum(1 for c in final_candidates if c.validation_status == "needs_review"),
        "rejected_count": sum(1 for c in final_candidates if c.validation_status == "rejected"),
        "review_items": len(all_reviews),
    }
