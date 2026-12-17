"""Allowlist-based structured fact extractor for resolved entities (D4-A)."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from rocket_ingestion.models.evidence import EvidenceRecord, compute_evidence_id
from rocket_ingestion.models.fact import ExtractedFact, compute_fact_id
from rocket_ingestion.models.normalized_record import NormalizedEntityRecord
from rocket_ingestion.models.question_candidate import QuestionReviewItem


@dataclass(frozen=True)
class AllowedPropertySpec:
    property_key: str
    wikidata_pid: str
    predicate_label: str
    value_type: str
    requires_qualifier: bool = False


DEFAULT_ALLOWED_PROPERTIES: dict[str, AllowedPropertySpec] = {
    "capital": AllowedPropertySpec("capital", "P36", "capital", "entity"),
    "chemical_symbol": AllowedPropertySpec("chemical_symbol", "P246", "chemical symbol", "string"),
    "atomic_number": AllowedPropertySpec("atomic_number", "P1086", "atomic number", "integer"),
    "orbital_period": AllowedPropertySpec("orbital_period", "P2146", "orbital period", "quantity"),
    "occupation": AllowedPropertySpec("occupation", "P106", "occupation", "entity"),
    "has_property": AllowedPropertySpec("has_property", "P1552", "has_property", "string"),
    "iso_3166_1_alpha2": AllowedPropertySpec("iso_3166_1_alpha2", "P297", "ISO 3166-1 alpha-2 code", "string"),
    # Phase B curated set-membership & relational properties (Wikidata CC0-1.0)
    "instance_of": AllowedPropertySpec("instance_of", "P31", "instance of", "entity"),
    "subclass_of": AllowedPropertySpec("subclass_of", "P279", "subclass of", "entity"),
    "parent_astronomical_body": AllowedPropertySpec(
        "parent_astronomical_body", "P397", "parent astronomical body", "entity"
    ),
    "author": AllowedPropertySpec("author", "P50", "author", "entity"),
    "creator": AllowedPropertySpec("creator", "P170", "creator", "entity"),
    "discoverer_or_inventor": AllowedPropertySpec(
        "discoverer_or_inventor", "P61", "discoverer or inventor", "entity"
    ),
    "shares_border_with": AllowedPropertySpec(
        "shares_border_with", "P47", "shares border with", "entity"
    ),
    "parent_taxon": AllowedPropertySpec("parent_taxon", "P171", "parent taxon", "entity"),
    "endemic_to": AllowedPropertySpec("endemic_to", "P183", "endemic to", "entity"),
    "inception": AllowedPropertySpec("inception", "P571", "inception", "quantity"),
}

_METADATA_ONLY_KEYS = {"instance_of_qid", "qualifiers"}


def extract_facts_from_entities(
    *,
    collection_run_id: str,
    entities: list[NormalizedEntityRecord],
    allowed_properties: dict[str, AllowedPropertySpec] | None = None,
) -> tuple[list[ExtractedFact], list[QuestionReviewItem]]:
    """
    Extracts structured `ExtractedFact` instances from resolved `NormalizedEntityRecord`s
    using a strict property allowlist. Unsupported properties or missing values produce
    `unsupported_fact` review items rather than silent drops.
    WordNet lexical records are never passed here and are never treated as entity facts.
    """
    allowlist = allowed_properties or DEFAULT_ALLOWED_PROPERTIES
    facts: list[ExtractedFact] = []
    review_items: list[QuestionReviewItem] = []
    now = datetime.now(UTC)

    for entity in entities:
        if entity.resolution_status != "resolved" or not entity.source_references:
            continue

        primary_ref = entity.source_references[0]
        ext_id = (
            entity.external_ids.get("wikidata_qid")
            or entity.external_ids.get("gbif_taxon_key")
            or primary_ref.source_record_id
        )
        raw_qualifiers = entity.properties.get("qualifiers", {})
        qualifiers_map = raw_qualifiers if isinstance(raw_qualifiers, dict) else {}

        for prop_key, prop_val in sorted(entity.properties.items()):
            if prop_key in _METADATA_ONLY_KEYS:
                continue

            spec = allowlist.get(prop_key)
            if spec is None:
                review_items.append(
                    QuestionReviewItem(
                        review_id=f"rev_{hashlib.sha256(f'{collection_run_id}:{entity.entity_id}:{prop_key}'.encode()).hexdigest()[:16]}",
                        collection_run_id=collection_run_id,
                        category="unsupported_fact",
                        message=f"Property {prop_key!r} on {entity.canonical_label!r} is not in the trivia allowlist",
                        details={"entity_id": entity.entity_id, "property_key": prop_key},
                        created_at=now,
                    )
                )
                continue

            if prop_val is None or (isinstance(prop_val, str) and not prop_val.strip()):
                review_items.append(
                    QuestionReviewItem(
                        review_id=f"rev_{hashlib.sha256(f'{collection_run_id}:{entity.entity_id}:{prop_key}:empty'.encode()).hexdigest()[:16]}",
                        collection_run_id=collection_run_id,
                        category="unsupported_fact",
                        message=f"Property {prop_key!r} on {entity.canonical_label!r} has an empty value",
                        details={"entity_id": entity.entity_id, "property_key": prop_key},
                        created_at=now,
                    )
                )
                continue

            val_str = str(prop_val).strip()
            prop_qualifiers: dict[str, Any] = {}
            if prop_key in qualifiers_map and isinstance(qualifiers_map[prop_key], dict):
                prop_qualifiers = dict(qualifiers_map[prop_key])

            evidence = EvidenceRecord(
                evidence_id=compute_evidence_id(
                    primary_ref.source,
                    primary_ref.source_record_id,
                    spec.wikidata_pid,
                    val_str,
                ),
                source=primary_ref.source,
                source_record_id=primary_ref.source_record_id,
                external_id=ext_id,
                property_id=spec.wikidata_pid,
                supporting_value=val_str,
                source_uri=primary_ref.source_uri,
                collection_run_id=primary_ref.collection_run_id,
                retrieved_at=primary_ref.retrieved_at,
                license_id=primary_ref.license_id,
            )

            fact_id = compute_fact_id(entity.entity_id, spec.wikidata_pid, val_str)
            facts.append(
                ExtractedFact(
                    fact_id=fact_id,
                    subject_entity_id=entity.entity_id,
                    subject_label=entity.canonical_label,
                    subject_type=entity.entity_type,
                    predicate_id=spec.wikidata_pid,
                    predicate_label=spec.predicate_label,
                    object_value=val_str,
                    value_type=spec.value_type,
                    qualifiers=prop_qualifiers,
                    source_record_id=primary_ref.source_record_id,
                    collection_run_id=primary_ref.collection_run_id,
                    evidence=[evidence],
                    retrieved_at=primary_ref.retrieved_at,
                )
            )

    return facts, review_items
