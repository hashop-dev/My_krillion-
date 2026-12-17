"""Deterministic template-based question generation interface (D4-A)."""

from __future__ import annotations

import hashlib
from abc import ABC, abstractmethod
from dataclasses import dataclass

from rocket_ingestion.models.fact import ExtractedFact
from rocket_ingestion.models.normalized_record import NormalizedEntityRecord
from rocket_ingestion.models.question_candidate import (
    CanonicalAnswer,
    QuestionCandidate,
    compute_question_content_hash,
)
from rocket_ingestion.processors.text_normalizer import normalize_comparison_key


@dataclass(frozen=True)
class QuestionTemplate:
    template_id: str
    predicate_id: str
    subject_type: str | None
    category: str
    prompt_pattern: str
    answer_role: str  # "object" or "subject"
    answer_type: str  # "entity" or "structured_value"


DEFAULT_QUESTION_TEMPLATES: list[QuestionTemplate] = [
    QuestionTemplate(
        template_id="tpl_country_capital_v1",
        predicate_id="P36",
        subject_type="country",
        category="geography",
        prompt_pattern="What is the capital of {subject}?",
        answer_role="object",
        answer_type="entity",
    ),
    QuestionTemplate(
        template_id="tpl_element_symbol_v1",
        predicate_id="P246",
        subject_type="chemical element",
        category="science",
        prompt_pattern="What is the chemical symbol for {subject}?",
        answer_role="object",
        answer_type="structured_value",
    ),
    QuestionTemplate(
        template_id="tpl_element_atomic_num_v1",
        predicate_id="P1086",
        subject_type="chemical element",
        category="science",
        prompt_pattern="What is the atomic number of {subject}?",
        answer_role="object",
        answer_type="structured_value",
    ),
    QuestionTemplate(
        template_id="tpl_planet_feature_v1",
        predicate_id="P1552",
        subject_type="planet",
        category="science",
        prompt_pattern="Which planet is known for its {object}?",
        answer_role="subject",
        answer_type="entity",
    ),
    QuestionTemplate(
        template_id="tpl_country_iso2_v1",
        predicate_id="P297",
        subject_type="country",
        category="geography",
        prompt_pattern="What is the two-letter ISO 3166-1 code for {subject}?",
        answer_role="object",
        answer_type="structured_value",
    ),
]


class QuestionGenerator(ABC):
    """Abstract question-generation interface (decoupled from pipeline orchestration)."""

    generation_method: str
    generation_version: str

    @abstractmethod
    def generate(
        self,
        facts: list[ExtractedFact],
        entities_by_id: dict[str, NormalizedEntityRecord],
    ) -> list[QuestionCandidate]:
        """Generates original `QuestionCandidate` drafts from extracted facts."""


class TemplateQuestionGenerator(QuestionGenerator):
    """Deterministic template-based question generator (no LLM dependency)."""

    generation_method = "deterministic_template"
    generation_version = "1.0.0"

    def __init__(self, templates: list[QuestionTemplate] | None = None) -> None:
        self.templates = templates or DEFAULT_QUESTION_TEMPLATES

    def generate(
        self,
        facts: list[ExtractedFact],
        entities_by_id: dict[str, NormalizedEntityRecord],
    ) -> list[QuestionCandidate]:
        candidates: list[QuestionCandidate] = []

        for fact in facts:
            subject_entity = entities_by_id.get(fact.subject_entity_id)
            if subject_entity is None or not subject_entity.source_references:
                continue

            matching = [
                tpl
                for tpl in self.templates
                if tpl.predicate_id == fact.predicate_id
                and (tpl.subject_type is None or tpl.subject_type == fact.subject_type)
            ]
            for tpl in matching:
                prompt = tpl.prompt_pattern.format(
                    subject=fact.subject_label,
                    object=fact.object_value,
                )

                if tpl.answer_role == "subject":
                    answer_label = fact.subject_label
                    answer_entity_id: str | None = fact.subject_entity_id
                else:
                    answer_label = fact.object_value
                    answer_entity_id = fact.object_entity_id

                norm_prompt = normalize_comparison_key(prompt, locale=subject_entity.locale)
                norm_answer = normalize_comparison_key(answer_label, locale=subject_entity.locale)
                content_hash = compute_question_content_hash(
                    normalized_question=norm_prompt,
                    normalized_answer=norm_answer,
                    locale=subject_entity.locale,
                    category=tpl.category,
                )
                qid_seed = f"{fact.fact_id}:{tpl.template_id}"
                question_id = f"qcand_{hashlib.sha256(qid_seed.encode()).hexdigest()[:16]}"

                canonical_answer = CanonicalAnswer(
                    entity_id=answer_entity_id,
                    display_label=answer_label,
                    normalized_label=norm_answer,
                    answer_type="entity" if tpl.answer_type == "entity" else "structured_value",
                    source_identifier=fact.source_record_id,
                    evidence_ids=[ev.evidence_id for ev in fact.evidence],
                )

                candidates.append(
                    QuestionCandidate(
                        question_id=question_id,
                        fact_id=fact.fact_id,
                        question_text=prompt,
                        locale=subject_entity.locale,
                        category=tpl.category,
                        difficulty_placeholder=1,
                        subject_entity_id=fact.subject_entity_id,
                        canonical_answer=canonical_answer,
                        evidence=list(fact.evidence),
                        generation_method=self.generation_method,
                        generation_version=self.generation_version,
                        template_id=tpl.template_id,
                        validation_status="needs_review",
                        editorial_status="pending_review",
                        source_references=list(subject_entity.source_references),
                        content_hash=content_hash,
                    )
                )

        return candidates
