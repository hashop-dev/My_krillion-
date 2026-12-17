"""Explainable deterministic difficulty classification independent of rarity (D4-B)."""

from __future__ import annotations

from datetime import UTC, datetime

from rocket_ingestion.models.curation import DifficultyClassification, DifficultyLevel
from rocket_ingestion.models.fact import ExtractedFact
from rocket_ingestion.models.question_candidate import QuestionCandidate

DIFFICULTY_CLASSIFIER_VERSION = "diff-rules-1.0.0"

_EASY_PREDICATES = {"P36", "P1552", "P31"}  # e.g., country capital, prominent feature, broad instance_of set
_MEDIUM_PREDICATES = {"P246", "P297", "P106", "P47", "P50", "P170", "P397", "P171", "P279"}
_HARD_PREDICATES = {"P1086", "P2146", "P61", "P183", "P571"}  # numeric, discoverer, endemic taxon, inception


def classify_question_difficulty(
    *,
    question: QuestionCandidate,
    fact: ExtractedFact | None,
) -> DifficultyClassification:
    """
    Classifies question difficulty (`easy` | `medium` | `hard`) using transparent,
    deterministic rules independent of answer rarity.
    """
    now = datetime.now(UTC)
    if fact is None:
        return DifficultyClassification(
            question_id=question.question_id,
            difficulty="medium",
            rationale="Defaulted to medium because source fact metadata was unavailable.",
            classification_version=DIFFICULTY_CLASSIFIER_VERSION,
            is_editorial_override=False,
            classified_at=now,
        )

    if fact.predicate_id in _EASY_PREDICATES and not question.validation_reasons:
        level: DifficultyLevel = "easy"
        rationale = f"Commonly taught direct fact ({fact.predicate_label}) with single-step recall."
    elif fact.predicate_id in _HARD_PREDICATES or fact.qualifiers:
        level = "hard"
        rationale = (
            f"Specific technical/numeric or qualified fact ({fact.predicate_label}) "
            "requiring specialized prerequisite knowledge."
        )
    elif fact.predicate_id in _MEDIUM_PREDICATES:
        level = "medium"
        rationale = f"Moderate-specificity structured fact ({fact.predicate_label})."
    else:
        level = "medium"
        rationale = f"Standard fact complexity for predicate {fact.predicate_id}."

    return DifficultyClassification(
        question_id=question.question_id,
        difficulty=level,
        rationale=rationale,
        classification_version=DIFFICULTY_CLASSIFIER_VERSION,
        is_editorial_override=False,
        classified_at=now,
    )


def apply_difficulty_override(
    *,
    existing: DifficultyClassification,
    difficulty: DifficultyLevel,
    rationale: str,
    reviewer_id: str,
) -> DifficultyClassification:
    """Applies an explicit editorial difficulty override while preserving version metadata."""
    if not rationale.strip():
        raise ValueError("Editorial difficulty override requires a non-empty rationale")
    return existing.model_copy(
        update={
            "difficulty": difficulty,
            "rationale": rationale.strip(),
            "is_editorial_override": True,
            "reviewer_id": reviewer_id,
            "classified_at": datetime.now(UTC),
        }
    )
