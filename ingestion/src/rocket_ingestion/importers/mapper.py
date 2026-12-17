"""Production-compatible mapping and pre-flight validation from D4-B bundles to Rocket schema."""

from __future__ import annotations

import json
from typing import Literal

from rocket_ingestion.models.curation import EditorialReviewBundle, ScoreVersionRecord
from rocket_ingestion.models.import_result import (
    ImportUnitReport,
    MappedAlias,
    MappedAnswerUnit,
    MappedDataSource,
    MappedEntity,
    MappedProductionUnit,
)
from rocket_ingestion.models.normalized_record import NormalizedEntityRecord
from rocket_ingestion.models.question_candidate import compute_multi_answer_content_hash
from rocket_ingestion.processors.answer_validator import APPROVED_LICENSES
from rocket_ingestion.processors.text_normalizer import (
    normalize_answer_alias_candidate,
    normalize_comparison_key,
    normalize_display_label,
)

DIFFICULTY_TO_SMALLINT: dict[str, int] = {
    "easy": 1,
    "medium": 3,
    "hard": 5,
}

ALIAS_TYPE_MAP: dict[str, str] = {
    "exact_equivalent": "exact",
    "abbreviation": "acronym",
    "spelling_variant": "spelling_variant",
    "transliteration": "transliteration",
    "contextual_equivalent": "synonym",
}


def map_bundle_to_production_unit(
    *,
    bundle: EditorialReviewBundle,
    score_version: ScoreVersionRecord,
    mode: Literal["unlimited", "daily"],
    version_number: int,
    entities_by_id: dict[str, NormalizedEntityRecord] | None = None,
) -> tuple[MappedProductionUnit | None, ImportUnitReport | None]:
    """
    Validates an `EditorialReviewBundle` (single- or multi-answer) and maps it into a
    `MappedProductionUnit` aligned with Migrations 0002 & 0003.
    Rejects unapproved, incomplete, duplicate, or unconfigured-score records without guessing.
    """
    qid = bundle.question_id

    if bundle.editorial_status != "approved":
        return (
            None,
            ImportUnitReport(
                question_id=qid,
                status="rejected_unapproved",
                reason=f"Editorial status is {bundle.editorial_status!r}; only 'approved' bundles can be imported",
            ),
        )

    if bundle.validation_status != "validated":
        return (
            None,
            ImportUnitReport(
                question_id=qid,
                status="rejected_unapproved",
                reason=f"Validation status is {bundle.validation_status!r}; only 'validated' bundles can be imported",
            ),
        )

    if not bundle.source_references or not bundle.evidence:
        return (
            None,
            ImportUnitReport(
                question_id=qid,
                status="rejected_incomplete",
                reason="Missing source_references or supporting evidence",
            ),
        )

    bad_licenses = [ev.license_id for ev in bundle.evidence if ev.license_id not in APPROVED_LICENSES]
    if bad_licenses:
        return (
            None,
            ImportUnitReport(
                question_id=qid,
                status="rejected_unapproved",
                reason=f"Unapproved evidence license(s): {sorted(set(bad_licenses))}",
            ),
        )

    if bundle.difficulty is None:
        return (
            None,
            ImportUnitReport(
                question_id=qid,
                status="rejected_incomplete",
                reason="Missing difficulty classification",
            ),
        )

    try:
        prompt = normalize_display_label(bundle.question_text)
    except ValueError as exc:
        return (
            None,
            ImportUnitReport(
                question_id=qid,
                status="rejected_incomplete",
                reason=f"Invalid prompt normalization: {exc}",
            ),
        )

    effective_entries = bundle.effective_answer_reviews()
    if bundle.answer_reviews:
        pending_answers = [ar for ar in effective_entries if ar.editorial_status == "pending_review"]
        if pending_answers:
            return (
                None,
                ImportUnitReport(
                    question_id=qid,
                    status="rejected_unapproved",
                    reason=f"{len(pending_answers)} answer(s) are still pending editorial review",
                ),
            )
        approved_entries = [ar for ar in effective_entries if ar.editorial_status == "approved"]
        if not approved_entries:
            return (
                None,
                ImportUnitReport(
                    question_id=qid,
                    status="rejected_unapproved",
                    reason="No editorially approved answers exist in bundle",
                ),
            )
    else:
        approved_entries = effective_entries

    evidence_by_id = {ev.evidence_id: ev for ev in bundle.evidence}
    ordered_all_evidence = sorted(
        bundle.evidence,
        key=lambda ev: (
            ev.source,
            ev.source_record_id,
            ev.property_id,
            ev.supporting_value,
            ev.evidence_id,
        ),
    )
    all_evidence_json = json.dumps(
        [ev.model_dump(mode="json") for ev in ordered_all_evidence],
        ensure_ascii=False,
        sort_keys=True,
    )

    mapped_answers: list[MappedAnswerUnit] = []
    seen_norm_answers: set[str] = set()

    for ar in approved_entries:
        if (
            ar.rarity is None
            or ar.rarity.status == "unresolved"
            or not ar.rarity.tier_code
            or ar.rarity.points is None
        ):
            return (
                None,
                ImportUnitReport(
                    question_id=qid,
                    status="rejected_incomplete",
                    reason=f"Rarity assignment is missing or unresolved for answer {ar.answer.display_label!r}",
                ),
            )

        if not score_version.tier_config or ar.rarity.tier_code not in score_version.tier_config:
            return (
                None,
                ImportUnitReport(
                    question_id=qid,
                    status="rejected_incomplete",
                    reason=(
                        f"Rarity tier {ar.rarity.tier_code!r} for answer {ar.answer.display_label!r} "
                        f"is not defined in score_version {score_version.version_name!r}"
                    ),
                ),
            )

        expected_points = score_version.tier_config[ar.rarity.tier_code]
        if expected_points != ar.rarity.points:
            return (
                None,
                ImportUnitReport(
                    question_id=qid,
                    status="rejected_conflict",
                    reason=(
                        f"Rarity points mismatch for tier {ar.rarity.tier_code!r} "
                        f"(answer {ar.answer.display_label!r}): "
                        f"bundle={ar.rarity.points} vs score_version={expected_points}"
                    ),
                ),
            )

        try:
            canon_display = normalize_display_label(ar.answer.display_label)
            canon_norm = normalize_answer_alias_candidate(canon_display, locale=bundle.locale)
        except ValueError as exc:
            return (
                None,
                ImportUnitReport(
                    question_id=qid,
                    status="rejected_incomplete",
                    reason=f"Invalid prompt or canonical answer normalization: {exc}",
                ),
            )

        if canon_norm in seen_norm_answers:
            return (
                None,
                ImportUnitReport(
                    question_id=qid,
                    status="rejected_conflict",
                    reason=f"Duplicate canonical answer {canon_display!r} in question {qid}",
                ),
            )
        seen_norm_answers.add(canon_norm)

        ans_ent = (
            (entities_by_id or {}).get(ar.answer.entity_id)
            if ar.answer.entity_id
            else None
        )
        if ans_ent is not None:
            entity_type = ans_ent.entity_type
            external_ids = dict(ans_ent.external_ids)
        else:
            entity_type = "answer_entity" if ar.answer.answer_type == "entity" else "value"
            external_ids = (
                {"wikidata_qid": ar.answer.source_identifier}
                if ar.answer.source_identifier.startswith("Q")
                else {"source_id": ar.answer.source_identifier}
            )

        mapped_aliases: list[MappedAlias] = []
        seen_aliases: set[tuple[str, str]] = set()
        for al in ar.accepted_aliases:
            if al.review_status != "approved":
                continue
            try:
                norm_al = normalize_answer_alias_candidate(al.alias_text, locale=al.locale)
            except ValueError:
                continue
            al_key = (al.locale, norm_al)
            if al_key in seen_aliases:
                continue
            seen_aliases.add(al_key)
            mapped_aliases.append(
                MappedAlias(
                    alias_text=normalize_display_label(al.alias_text),
                    normalized_alias=norm_al,
                    locale=al.locale,
                    alias_type=ALIAS_TYPE_MAP.get(al.classification, "synonym"),
                )
            )

        # For multi-answer bundles, attach answer-specific evidence records when matched;
        # preserve full sorted evidence for single-answer bundles.
        if len(approved_entries) > 1:
            ans_ev_records = [
                evidence_by_id[eid] for eid in ar.answer.evidence_ids if eid in evidence_by_id
            ]
            if not ans_ev_records:
                return (
                    None,
                    ImportUnitReport(
                        question_id=qid,
                        status="rejected_incomplete",
                        reason=f"Answer {canon_display!r} lacks matching evidence records",
                    ),
                )
            ordered_ans_ev = sorted(
                ans_ev_records,
                key=lambda ev: (
                    ev.source,
                    ev.source_record_id,
                    ev.property_id,
                    ev.supporting_value,
                    ev.evidence_id,
                ),
            )
            ans_evidence_json = json.dumps(
                [ev.model_dump(mode="json") for ev in ordered_ans_ev],
                ensure_ascii=False,
                sort_keys=True,
            )
        else:
            ans_evidence_json = all_evidence_json

        mapped_answers.append(
            MappedAnswerUnit(
                entity=MappedEntity(
                    entity_type=entity_type,
                    canonical_label=canon_display,
                    locale=bundle.locale,
                    external_ids=external_ids,
                ),
                normalized_answer=canon_norm,
                evidence=ans_evidence_json,
                aliases=mapped_aliases,
                tier_code=ar.rarity.tier_code,
                points=ar.rarity.points,
                rarity_rationale=ar.rarity.rationale,
            )
        )

    primary_ref = bundle.source_references[0]
    primary_answer = mapped_answers[0]
    content_hash = compute_multi_answer_content_hash(
        normalized_question=normalize_comparison_key(prompt, locale=bundle.locale),
        normalized_answers=[ma.normalized_answer for ma in mapped_answers],
        locale=bundle.locale,
        category=bundle.category,
    )

    unit = MappedProductionUnit(
        staging_question_id=qid,
        data_source=MappedDataSource(
            name=primary_ref.source,
            source_url=primary_ref.source_uri or f"urn:rocket:source:{primary_ref.source}:{primary_ref.source_record_id}",
            dataset_version=primary_ref.source_version,
            license_id=primary_ref.license_id,
            attribution=f"{primary_ref.source} ({primary_ref.license_id})",
            retrieved_at=primary_ref.retrieved_at,
        ),
        entity=primary_answer.entity,
        prompt=prompt,
        category=bundle.category,
        difficulty=DIFFICULTY_TO_SMALLINT[bundle.difficulty.difficulty],
        locale=bundle.locale,
        content_hash=content_hash,
        evidence=primary_answer.evidence if len(mapped_answers) == 1 else all_evidence_json,
        aliases=primary_answer.aliases,
        score_version_mode=mode,
        score_version_number=version_number,
        tier_config=dict(score_version.tier_config),
        tier_code=primary_answer.tier_code,
        points=primary_answer.points,
        rarity_rationale=primary_answer.rarity_rationale,
        answers=mapped_answers,
    )
    return unit, None
