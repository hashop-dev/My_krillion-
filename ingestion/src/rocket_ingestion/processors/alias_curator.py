"""Conservative answer alias candidate generation and classification (D4-B)."""

from __future__ import annotations

import re

from rocket_ingestion.models.alias_candidate import (
    AliasCandidate,
    AliasClassification,
    compute_alias_id,
)
from rocket_ingestion.models.normalized_record import (
    NormalizedEntityRecord,
    NormalizedLexicalRecord,
)
from rocket_ingestion.models.question_candidate import QuestionCandidate
from rocket_ingestion.processors.text_normalizer import normalize_answer_alias_candidate

_ABBREV_RULES: dict[str, list[tuple[str, AliasClassification, str]]] = {
    "united states of america": [
        ("United States", "contextual_equivalent", "Common short-form country name"),
        ("USA", "abbreviation", "Standard ISO/English acronym"),
        ("U.S.A.", "abbreviation", "Dotted acronym variant"),
        ("America", "ambiguous", "Commonly refers to USA but also continents"),
    ],
    "united kingdom": [
        ("UK", "abbreviation", "Standard country abbreviation"),
        ("Britain", "contextual_equivalent", "Commonly used colloquial form; editor to verify"),
    ],
}


def classify_alias_candidate(
    *,
    canonical_normalized: str,
    alias_text: str,
    alias_normalized: str,
    source: str,
) -> tuple[AliasClassification, float, str]:
    """Deterministically classifies a candidate alias without auto-approving it."""
    if not alias_normalized or len(alias_normalized) > 200:
        return ("invalid", 0.0, "Alias violates 1..200 Unicode code-point requirement")

    if alias_normalized == canonical_normalized:
        return ("exact_equivalent", 1.0, "Exact match after Rocket NFKC/whitespace/case normalization")

    if source == "wordnet":
        return (
            "related_but_not_equivalent",
            0.35,
            "WordNet synset lemma; lexical relation does not guarantee trivia equivalence",
        )

    # Check known abbreviation / acronym pattern (all caps short token <= 6 chars)
    stripped = alias_text.strip()
    if stripped.isupper() and 2 <= len(stripped.replace(".", "")) <= 6:
        return ("abbreviation", 0.8, "Uppercase abbreviation/acronym candidate")

    # Spelling / punctuation variant (e.g. St. <-> Saint)
    if ("st." in alias_normalized and "saint" in canonical_normalized) or (
        "saint" in alias_normalized and "st." in canonical_normalized
    ):
        return ("spelling_variant", 0.85, "Standard St./Saint spelling variant")

    # Broad single-word subset of multi-word canonical name can be ambiguous
    canon_tokens = canonical_normalized.split()
    alias_tokens = alias_normalized.split()
    if len(canon_tokens) >= 2 and len(alias_tokens) == 1 and alias_tokens[0] in canon_tokens:
        return (
            "ambiguous",
            0.5,
            "Single-token subset of multi-word canonical answer; check for homonyms",
        )

    return (
        "contextual_equivalent",
        0.7,
        "Source alternative label; requires human editorial confirmation",
    )


def generate_alias_candidates(
    *,
    candidates: list[QuestionCandidate],
    entities_by_id: dict[str, NormalizedEntityRecord],
    lexical_records: list[NormalizedLexicalRecord] | None = None,
    editorial_additions: dict[str, list[str]] | None = None,
) -> list[AliasCandidate]:
    """
    Generates conservative, Rocket-runtime-compatible `AliasCandidate`s for review.
    Never auto-approves any generated alias.
    """
    results: list[AliasCandidate] = []
    seen_per_question: set[tuple[str, str]] = set()
    lex_by_norm: dict[str, list[NormalizedLexicalRecord]] = {}
    for lex in lexical_records or []:
        for norm_lemma in lex.normalized_lemmas:
            lex_by_norm.setdefault(norm_lemma, []).append(lex)

    for q in candidates:
        canon_norm = q.canonical_answer.normalized_label
        ev_ids = [ev.evidence_id for ev in q.evidence]
        raw_candidates: list[tuple[str, str, str, str, AliasClassification | None, str | None]] = []

        # 1. Entity alternative labels (when answer is entity-backed)
        ans_entity_id = q.canonical_answer.entity_id
        if ans_entity_id and ans_entity_id in entities_by_id:
            ent = entities_by_id[ans_entity_id]
            for alt in ent.alternative_labels:
                raw_candidates.append(
                    (alt, ent.source_references[0].source, ent.source_references[0].source_record_id, "entity_alternative_label", None, None)
                )

        # 2. Conservative rule-based variants (e.g. USA, St./Saint)
        if canon_norm in _ABBREV_RULES:
            for alt_text, cls_override, note in _ABBREV_RULES[canon_norm]:
                raw_candidates.append(
                    (alt_text, "rocket_rules", q.canonical_answer.source_identifier, "rule_variant", cls_override, note)
                )
        if re.search(r"\bSt\.\s+", q.canonical_answer.display_label):
            saint_variant = re.sub(r"\bSt\.\s+", "Saint ", q.canonical_answer.display_label)
            raw_candidates.append(
                (saint_variant, "rocket_rules", q.canonical_answer.source_identifier, "spelling_rule", "spelling_variant", "St. -> Saint variant")
            )

        # 3. WordNet lexical candidates (for review only!)
        for lex in lex_by_norm.get(canon_norm, []):
            for lemma in lex.lemmas:
                if lemma.lower() != canon_norm:
                    raw_candidates.append(
                        (lemma, "wordnet", f"{lex.part_of_speech}:{lex.synset_offset}", "wordnet_synset", None, None)
                    )

        # 4. Explicit editorial additions
        for ed_alias in (editorial_additions or {}).get(q.question_id, []):
            raw_candidates.append(
                (ed_alias, "editorial", q.question_id, "editorial_addition", None, "Manually proposed editorial alias")
            )

        for alias_text, src, src_id, method, kind_override, note_override in raw_candidates:
            try:
                norm_alias = normalize_answer_alias_candidate(alias_text, locale=q.locale)
            except ValueError as exc:
                results.append(
                    AliasCandidate(
                        alias_id=compute_alias_id(q.question_id, f"invalid:{alias_text[:32]}"),
                        question_id=q.question_id,
                        canonical_answer_id=q.canonical_answer.source_identifier,
                        alias_text=alias_text or "<empty>",
                        normalized_alias="<invalid>",
                        locale=q.locale,
                        classification="invalid",
                        source=src,
                        source_record_id=src_id,
                        evidence_ids=ev_ids,
                        generation_method=method,
                        confidence=0.0,
                        rationale=str(exc),
                        review_status="rejected",
                    )
                )
                continue

            if norm_alias == canon_norm:
                continue
            dedup_key = (q.question_id, norm_alias)
            if dedup_key in seen_per_question:
                continue
            seen_per_question.add(dedup_key)

            classified_kind, conf, default_note = classify_alias_candidate(
                canonical_normalized=canon_norm,
                alias_text=alias_text,
                alias_normalized=norm_alias,
                source=src,
            )
            final_classification: AliasClassification = (
                kind_override if kind_override is not None else classified_kind
            )
            results.append(
                AliasCandidate(
                    alias_id=compute_alias_id(q.question_id, norm_alias),
                    question_id=q.question_id,
                    canonical_answer_id=q.canonical_answer.source_identifier,
                    alias_text=alias_text.strip(),
                    normalized_alias=norm_alias,
                    locale=q.locale,
                    classification=final_classification,
                    source=src,
                    source_record_id=src_id,
                    evidence_ids=ev_ids,
                    generation_method=method,
                    confidence=conf,
                    rationale=note_override or default_note,
                    review_status="pending_review",
                )
            )

    return results
