"""Unit tests for Phase B expanded property allowlist, set-aggregation generator, and catalog."""

from __future__ import annotations

from datetime import UTC, datetime

from rocket_ingestion.datasets.phase_b_catalog import PHASE_B_CATALOG
from rocket_ingestion.models.normalized_record import NormalizedEntityRecord, SourceReference
from rocket_ingestion.processors.fact_extractor import (
    DEFAULT_ALLOWED_PROPERTIES,
    extract_facts_from_entities,
)
from rocket_ingestion.processors.question_generator import (
    SetAggregationQuestionGenerator,
    SetQuestionSpec,
)


def test_expanded_property_allowlist_contains_phase_b_properties() -> None:
    expected_pids = {
        "P31",
        "P279",
        "P397",
        "P50",
        "P170",
        "P61",
        "P47",
        "P171",
        "P183",
        "P571",
    }
    actual_pids = {spec.wikidata_pid for spec in DEFAULT_ALLOWED_PROPERTIES.values()}
    assert expected_pids.issubset(actual_pids)


def test_set_aggregation_generator_groups_verified_entities_and_enforces_min_answers() -> None:
    now = datetime.now(UTC)

    def _ent(qid: str, label: str, parent_body: str) -> NormalizedEntityRecord:
        return NormalizedEntityRecord(
            entity_id=f"ent_{qid.lower()}_00000000",
            canonical_label=label,
            normalized_label=label.lower(),
            locale="en",
            entity_type="natural satellite",
            external_ids={"wikidata_qid": qid},
            properties={"parent_astronomical_body": parent_body},
            source_references=[
                SourceReference(
                    source="wikidata",
                    source_record_id=qid,
                    raw_record_id=f"raw_{qid}",
                    collection_run_id="run-set-test",
                    source_version="wdqs-test",
                    license_id="CC0-1.0",
                    source_uri=f"https://www.wikidata.org/wiki/{qid}",
                    retrieved_at=now,
                )
            ],
            resolution_status="resolved",
            confidence=1.0,
        )

    entities = [
        _ent("Q3143", "Europa", "Jupiter"),
        _ent("Q3123", "Io", "Jupiter"),
        _ent("Q3169", "Ganymede", "Jupiter"),
        _ent("Q2565", "Titan", "Saturn"),
    ]
    entities_by_id = {e.entity_id: e for e in entities}
    facts, reviews = extract_facts_from_entities(
        collection_run_id="run-set-test",
        entities=entities,
    )
    assert len(facts) == 4
    assert reviews == []

    gen = SetAggregationQuestionGenerator(
        [
            SetQuestionSpec(
                template_id="tpl_set_planet_moons_v1",
                prompt="Name a moon of Jupiter",
                category="space",
                predicate_id="P397",
                object_value_match="Jupiter",
                inclusion_criterion="Named moons of Jupiter",
                subject_entity_id="set_jupiter",
                min_answers=3,
            ),
            SetQuestionSpec(
                template_id="tpl_set_planet_moons_v1",
                prompt="Name a moon of Saturn",
                category="space",
                predicate_id="P397",
                object_value_match="Saturn",
                inclusion_criterion="Named moons of Saturn",
                subject_entity_id="set_saturn",
                min_answers=3,
            ),
        ]
    )
    candidates = gen.generate(facts, entities_by_id)
    # Jupiter has 3 verified answers -> emitted; Saturn has only 1 (< min_answers=3) -> skipped
    assert len(candidates) == 1
    cand = candidates[0]
    assert cand.question_text == "Name a moon of Jupiter"
    assert len(cand.accepted_answers) == 3
    assert {a.display_label for a in cand.accepted_answers} == {"Europa", "Io", "Ganymede"}
    assert cand.editorial_status == "pending_review"


def test_phase_b_catalog_covers_eight_categories_with_valid_specs() -> None:
    categories = {s.category for s in PHASE_B_CATALOG}
    assert categories == {
        "geography",
        "science",
        "space",
        "nature",
        "history",
        "technology",
        "human_achievements",
        "arts_and_culture",
    }
    assert len(PHASE_B_CATALOG) >= 80
    multi = [s for s in PHASE_B_CATALOG if len(s.answers) >= 3]
    assert len(multi) >= 75
    slugs = [s.slug for s in PHASE_B_CATALOG]
    assert len(slugs) == len(set(slugs))
