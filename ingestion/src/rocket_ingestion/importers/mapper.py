"""Production-compatible mapping and pre-flight validation from D4-B bundles to Rocket schema."""

from __future__ import annotations

import json
from typing import Literal

from rocket_ingestion.models.curation import EditorialReviewBundle, ScoreVersionRecord
from rocket_ingestion.models.import_result import (
    ImportUnitReport,
    MappedAlias,
    MappedDataSource,
    MappedEntity,
    MappedProductionUnit,
)
from rocket_ingestion.models.normalized_record import NormalizedEntityRecord
from rocket_ingestion.models.question_candidate import compute_question_content_hash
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
    Validates an `EditorialReviewBundle` and maps it into a `MappedProductionUnit`
    aligned with Migrations 0002 & 0003.
    Rejects unapproved, incomplete, or unconfigured-score records without guessing.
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

    if bundle.difficulty is None:
        return (
            None,
            ImportUnitReport(
                question_id=qid,
                status="rejected_incomplete",
                reason="Missing difficulty classification",
            ),
        )

    if (
        bundle.rarity is None
        or bundle.rarity.status == "unresolved"
        or not bundle.rarity.tier_code
        or bundle.rarity.points is None
    ):
        return (
            None,
            ImportUnitReport(
                question_id=qid,
                status="rejected_incomplete",
                reason="Rarity assignment is missing or unresolved",
            ),
        )

    if not score_version.tier_config or bundle.rarity.tier_code not in score_version.tier_config:
        return (
            None,
            ImportUnitReport(
                question_id=qid,
                status="rejected_incomplete",
                reason=f"Rarity tier {bundle.rarity.tier_code!r} is not defined in score_version {score_version.version_name!r}",
            ),
        )

    expected_points = score_version.tier_config[bundle.rarity.tier_code]
    if expected_points != bundle.rarity.points:
        return (
            None,
            ImportUnitReport(
                question_id=qid,
                status="rejected_conflict",
                reason=(
                    f"Rarity points mismatch for tier {bundle.rarity.tier_code!r}: "
                    f"bundle={bundle.rarity.points} vs score_version={expected_points}"
                ),
            ),
        )

    try:
        prompt = normalize_display_label(bundle.question_text)
        canon_display = normalize_display_label(bundle.canonical_answer.display_label)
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

    primary_ref = bundle.source_references[0]

    # Resolve entity metadata (answer entity if entity-backed, else canonical answer label)
    ans_ent = (
        (entities_by_id or {}).get(bundle.canonical_answer.entity_id)
        if bundle.canonical_answer.entity_id
        else None
    )
    if ans_ent is not None:
        entity_type = ans_ent.entity_type
        external_ids = dict(ans_ent.external_ids)
    else:
        entity_type = "answer_entity" if bundle.canonical_answer.answer_type == "entity" else "value"
        external_ids = (
            {"wikidata_qid": bundle.canonical_answer.source_identifier}
            if bundle.canonical_answer.source_identifier.startswith("Q")
            else {"source_id": bundle.canonical_answer.source_identifier}
        )

    mapped_aliases: list[MappedAlias] = []
    for al in bundle.accepted_aliases:
        if al.review_status != "approved":
            continue
        try:
            norm_al = normalize_answer_alias_candidate(al.alias_text, locale=al.locale)
        except ValueError:
            continue
        mapped_aliases.append(
            MappedAlias(
                alias_text=normalize_display_label(al.alias_text),
                normalized_alias=norm_al,
                locale=al.locale,
                alias_type=ALIAS_TYPE_MAP.get(al.classification, "synonym"),
            )
        )

    content_hash = compute_question_content_hash(
        normalized_question=normalize_comparison_key(prompt, locale=bundle.locale),
        normalized_answer=canon_norm,
        locale=bundle.locale,
        category=bundle.category,
    )
    ordered_evidence = sorted(
        bundle.evidence,
        key=lambda ev: (
            ev.source,
            ev.source_record_id,
            ev.property_id,
            ev.supporting_value,
            ev.evidence_id,
        ),
    )
    evidence_summary = json.dumps(
        [ev.model_dump(mode="json") for ev in ordered_evidence],
        ensure_ascii=False,
        sort_keys=True,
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
        entity=MappedEntity(
            entity_type=entity_type,
            canonical_label=canon_display,
            locale=bundle.locale,
            external_ids=external_ids,
        ),
        prompt=prompt,
        category=bundle.category,
        difficulty=DIFFICULTY_TO_SMALLINT[bundle.difficulty.difficulty],
        locale=bundle.locale,
        content_hash=content_hash,
        evidence=evidence_summary,
        aliases=mapped_aliases,
        score_version_mode=mode,
        score_version_number=version_number,
        tier_config=dict(score_version.tier_config),
        tier_code=bundle.rarity.tier_code,
        points=bundle.rarity.points,
        rarity_rationale=bundle.rarity.rationale,
    )
    return unit, None
