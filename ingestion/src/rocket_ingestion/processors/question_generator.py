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
    compute_answer_id,
    compute_multi_answer_content_hash,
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


@dataclass(frozen=True)
class SetQuestionSpec:
    """Declarative specification for an evidence-backed open-ended set-aggregation prompt."""

    template_id: str
    prompt: str
    category: str
    predicate_id: str
    object_value_match: str
    inclusion_criterion: str
    subject_entity_id: str
    min_answers: int = 3
    locale: str = "en"


class SetAggregationQuestionGenerator(QuestionGenerator):
    """
    Deterministic evidence-backed set-aggregation question generator (Phase B).
    Groups multiple verified `ExtractedFact`s sharing `(predicate_id, object_value)`
    into one open-ended multi-answer `QuestionCandidate`.
    Never fabricates answers or emits sets below `min_answers`.
    """

    generation_method = "set_aggregation"
    generation_version = "1.0.0"

    def __init__(self, specs: list[SetQuestionSpec]) -> None:
        self.specs = specs

    def generate(
        self,
        facts: list[ExtractedFact],
        entities_by_id: dict[str, NormalizedEntityRecord],
    ) -> list[QuestionCandidate]:
        candidates: list[QuestionCandidate] = []
        facts_by_key: dict[tuple[str, str], list[ExtractedFact]] = {}
        for fact in facts:
            key = (fact.predicate_id, fact.object_value.strip().lower())
            facts_by_key.setdefault(key, []).append(fact)

        for spec in self.specs:
            matching_facts = facts_by_key.get(
                (spec.predicate_id, spec.object_value_match.strip().lower()), []
            )
            answers: list[CanonicalAnswer] = []
            evidences = []
            source_refs = []
            seen_norms: set[str] = set()
            seen_ev_ids: set[str] = set()
            seen_ref_keys: set[tuple[str, str]] = set()

            for fact in sorted(matching_facts, key=lambda f: f.subject_label.lower()):
                ent = entities_by_id.get(fact.subject_entity_id)
                if ent is None or not ent.source_references or not fact.evidence:
                    continue
                norm_label = normalize_comparison_key(ent.canonical_label, locale=spec.locale)
                if norm_label in seen_norms:
                    continue
                seen_norms.add(norm_label)

                src_id = ent.external_ids.get("wikidata_qid") or ent.source_references[0].source_record_id
                answers.append(
                    CanonicalAnswer(
                        answer_id=compute_answer_id(src_id, norm_label),
                        entity_id=ent.entity_id,
                        display_label=ent.canonical_label,
                        normalized_label=norm_label,
                        answer_type="entity",
                        source_identifier=src_id,
                        evidence_ids=[ev.evidence_id for ev in fact.evidence],
                        source_references=list(ent.source_references),
                    )
                )
                for ev in fact.evidence:
                    if ev.evidence_id not in seen_ev_ids:
                        seen_ev_ids.add(ev.evidence_id)
                        evidences.append(ev)
                for ref in ent.source_references:
                    rk = (ref.source, ref.source_record_id)
                    if rk not in seen_ref_keys:
                        seen_ref_keys.add(rk)
                        source_refs.append(ref)

            if len(answers) < spec.min_answers or not evidences or not source_refs:
                continue

            norm_prompt = normalize_comparison_key(spec.prompt, locale=spec.locale)
            content_hash = compute_multi_answer_content_hash(
                normalized_question=norm_prompt,
                normalized_answers=[a.normalized_label for a in answers],
                locale=spec.locale,
                category=spec.category,
            )
            qid_seed = f"set:{spec.template_id}:{spec.predicate_id}:{spec.object_value_match.lower()}"
            question_id = f"qcand_{hashlib.sha256(qid_seed.encode()).hexdigest()[:16]}"
            fact_id = f"fact_set_{hashlib.sha256(qid_seed.encode()).hexdigest()[:16]}"

            candidates.append(
                QuestionCandidate(
                    question_id=question_id,
                    fact_id=fact_id,
                    question_text=spec.prompt,
                    locale=spec.locale,
                    category=spec.category,
                    difficulty_placeholder=2,
                    subject_entity_id=spec.subject_entity_id,
                    canonical_answer=answers[0],
                    accepted_answers=answers,
                    evidence=evidences,
                    generation_method=self.generation_method,
                    generation_version=self.generation_version,
                    template_id=spec.template_id,
                    validation_status="validated",
                    editorial_status="pending_review",
                    source_references=source_refs,
                    content_hash=content_hash,
                )
            )

        return candidates
