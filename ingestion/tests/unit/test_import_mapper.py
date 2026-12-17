from __future__ import annotations

import json
from datetime import UTC, datetime

from rocket_ingestion.importers.mapper import map_bundle_to_production_unit
from rocket_ingestion.models.alias_candidate import AliasCandidate
from rocket_ingestion.models.curation import (
    DifficultyClassification,
    EditorialReviewBundle,
    RarityAssignment,
    ScoreVersionRecord,
)
from rocket_ingestion.models.evidence import EvidenceRecord
from rocket_ingestion.models.normalized_record import SourceReference
from rocket_ingestion.models.question_candidate import CanonicalAnswer


def _make_bundle(
    *,
    editorial_status: str = "approved",
    validation_status: str = "validated",
    rarity_status: str = "draft",
    tier_code: str | None = "COMMON",
    points: int | None = 10,
) -> tuple[EditorialReviewBundle, ScoreVersionRecord]:
    now = datetime.now(UTC)
    ev = EvidenceRecord(
        evidence_id="ev_12345678",
        source="wikidata",
        source_record_id="Q17",
        external_id="Q17",
        property_id="P36",
        supporting_value="Tokyo",
        source_uri="https://www.wikidata.org/wiki/Q17",
        collection_run_id="run-map",
        retrieved_at=now,
        license_id="CC0-1.0",
    )
    ref = SourceReference(
        source="wikidata",
        source_record_id="Q17",
        raw_record_id="raw_j",
        collection_run_id="run-map",
        source_version="wdqs-live",
        license_id="CC0-1.0",
        source_uri="https://www.wikidata.org/wiki/Q17",
        retrieved_at=now,
    )
    sv = ScoreVersionRecord(
        score_version_id="sv_12345678",
        version_name="v1",
        tier_config={"COMMON": 10, "RARE": 60},
        status="draft",
        created_at=now,
    )
    bundle = EditorialReviewBundle(
        question_id="q_map_0001",
        question_text="What is the capital of Japan?",
        locale="en",
        category="geography",
        canonical_answer=CanonicalAnswer(
            display_label="Tokyo",
            normalized_label="tokyo",
            answer_type="entity",
            source_identifier="Q1490",
            evidence_ids=[ev.evidence_id],
        ),
        evidence=[ev],
        accepted_aliases=[
            AliasCandidate(
                alias_id="alias_12345678",
                question_id="q_map_0001",
                canonical_answer_id="Q1490",
                alias_text="Tokyo Metropolis",
                normalized_alias="tokyo metropolis",
                locale="en",
                classification="contextual_equivalent",
                source="wikidata",
                source_record_id="Q1490",
                evidence_ids=[ev.evidence_id],
                generation_method="entity_alternative_label",
                confidence=0.8,
                rationale="Approved",
                review_status="approved",
            )
        ],
        difficulty=DifficultyClassification(
            question_id="q_map_0001",
            difficulty="easy",
            rationale="Common capital",
            classification_version="1.0.0",
            classified_at=now,
        ),
        rarity=RarityAssignment(
            assignment_id="rar_12345678",
            question_id="q_map_0001",
            canonical_answer_label="Tokyo",
            score_version_id=sv.score_version_id,
            score_version_name=sv.version_name,
            tier_code=tier_code,
            points=points,
            rationale="Well-known",
            status=rarity_status,  # type: ignore[arg-type]
            assigned_at=now,
        ),
        source_references=[ref],
        validation_status=validation_status,  # type: ignore[arg-type]
        editorial_status=editorial_status,  # type: ignore[arg-type]
    )
    return bundle, sv


def test_mapper_maps_approved_bundle_and_rejects_unapproved_or_incomplete() -> None:
    bundle, sv = _make_bundle()
    unit, err = map_bundle_to_production_unit(
        bundle=bundle,
        score_version=sv,
        mode="unlimited",
        version_number=1,
    )
    assert err is None
    assert unit is not None
    assert unit.difficulty == 1
    assert unit.points == 10
    assert len(unit.aliases) == 1
    assert unit.aliases[0].normalized_alias == "tokyo metropolis"

    unapproved, _ = _make_bundle(editorial_status="pending_review")
    u2, err2 = map_bundle_to_production_unit(
        bundle=unapproved, score_version=sv, mode="unlimited", version_number=1
    )
    assert u2 is None and err2 is not None and err2.status == "rejected_unapproved"

    unresolved_rar, _ = _make_bundle(rarity_status="unresolved", tier_code=None, points=None)
    u3, err3 = map_bundle_to_production_unit(
        bundle=unresolved_rar, score_version=sv, mode="unlimited", version_number=1
    )
    assert u3 is None and err3 is not None and err3.status == "rejected_incomplete"

    mismatch_pts, _ = _make_bundle(tier_code="COMMON", points=999)
    u4, err4 = map_bundle_to_production_unit(
        bundle=mismatch_pts, score_version=sv, mode="unlimited", version_number=1
    )
    assert u4 is None and err4 is not None and err4.status == "rejected_conflict"


def test_mapper_preserves_multiple_evidence_records_deterministically() -> None:
    bundle, sv = _make_bundle()
    now = bundle.evidence[0].retrieved_at
    second_ev = bundle.evidence[0].model_copy(
        update={
            "evidence_id": "ev_gbif_9999",
            "source": "gbif",
            "source_record_id": "9999",
            "external_id": "9999",
            "property_id": "taxonKey",
            "supporting_value": "Tokyo",
            "license_id": "CC-BY-4.0",
            "retrieved_at": now,
        }
    )
    b_forward = bundle.model_copy(update={"evidence": [bundle.evidence[0], second_ev]})
    b_reverse = bundle.model_copy(update={"evidence": [second_ev, bundle.evidence[0]]})

    u_fwd, _ = map_bundle_to_production_unit(
        bundle=b_forward, score_version=sv, mode="unlimited", version_number=1
    )
    u_rev, _ = map_bundle_to_production_unit(
        bundle=b_reverse, score_version=sv, mode="unlimited", version_number=1
    )
    assert u_fwd is not None and u_rev is not None
    assert u_fwd.evidence == u_rev.evidence
    parsed = json.loads(u_fwd.evidence)
    assert len(parsed) == 2
    assert parsed[0]["source"] == "gbif"
    assert parsed[0]["license_id"] == "CC-BY-4.0"
    assert parsed[1]["source"] == "wikidata"
    assert parsed[1]["license_id"] == "CC0-1.0"
