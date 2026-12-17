from __future__ import annotations

from datetime import UTC, datetime

from rocket_ingestion.models.entity_candidate import EntityCandidate, RedirectMapping
from rocket_ingestion.models.normalized_record import SourceReference
from rocket_ingestion.processors.entity_resolver import EntityResolver


def _cand(
    *,
    cid: str,
    label: str,
    entity_type: str = "country",
    qid: str | None = None,
    redirect: RedirectMapping | None = None,
) -> EntityCandidate:
    ext = {"wikidata_qid": qid} if qid else {}
    return EntityCandidate(
        candidate_id=cid,
        source="wikidata",
        source_record_id=qid or cid,
        canonical_label=label,
        normalized_label=label.lower(),
        locale="en",
        entity_type=entity_type,
        external_ids=ext,
        redirect=redirect,
        source_reference=SourceReference(
            source="wikidata",
            source_record_id=qid or cid,
            raw_record_id=f"raw_{cid}",
            collection_run_id="run-res",
            source_version="wdqs-live",
            license_id="CC0-1.0",
            retrieved_at=datetime.now(UTC),
        ),
    )


def test_exact_qid_matching_and_multi_source_merge() -> None:
    resolver = EntityResolver()
    out = resolver.resolve_batch(
        [
            _cand(cid="c1", label="Canada", qid="Q16"),
            _cand(cid="c2", label="Dominion of Canada", qid="Q16"),
        ]
    )
    assert len(out.entities) == 1
    assert out.entities[0].canonical_label == "Canada"
    assert "Dominion of Canada" in out.entities[0].alternative_labels
    assert len(out.entities[0].source_references) == 2
    assert all(d.status == "resolved" for d in out.decisions)


def test_distinct_qids_with_homonym_labels_are_not_merged() -> None:
    resolver = EntityResolver()
    out = resolver.resolve_batch(
        [
            _cand(cid="c1", label="Mercury", entity_type="planet", qid="Q308"),
            _cand(cid="c2", label="Mercury", entity_type="chemical element", qid="Q925"),
            _cand(cid="c3", label="Mercury", entity_type="planet", qid="Q999999"),
        ]
    )
    assert out.decisions[0].status == "resolved"
    assert out.decisions[1].status == "resolved"
    # c3 shares (mercury, en, planet) with Q308 but has a different QID -> flagged ambiguous!
    assert out.decisions[2].status == "ambiguous_needs_review"
    assert len(out.entities) == 2


def test_conflicting_entity_type_on_same_qid_and_missing_id_rapidfuzz() -> None:
    resolver = EntityResolver()
    out = resolver.resolve_batch(
        [
            _cand(cid="c1", label="United States", entity_type="country", qid="Q30"),
            _cand(cid="c2", label="United States", entity_type="city", qid="Q30"),
            _cand(cid="c3", label="United States of America", entity_type="country", qid=None),
            _cand(cid="c4", label="Completely Unknown Thing", entity_type="misc", qid=None),
        ]
    )
    assert out.decisions[0].status == "resolved"
    assert out.decisions[1].status == "ambiguous_needs_review"
    assert out.decisions[2].status == "ambiguous_needs_review"
    assert out.decisions[2].candidate_matches[0].match_method == "rapidfuzz_candidate"
    assert out.decisions[3].status == "unresolved"


def test_redirect_handling() -> None:
    resolver = EntityResolver()
    out = resolver.resolve_batch(
        [
            _cand(cid="c1", label="France", entity_type="country", qid="Q142"),
            _cand(
                cid="c2",
                label="French Republic",
                entity_type="country",
                qid="Q142000",
                redirect=RedirectMapping(
                    source="wikidata",
                    from_id="Q142000",
                    to_id="Q142",
                    is_deprecated=False,
                    reason="Merged into Q142",
                ),
            ),
        ]
    )
    assert out.decisions[1].status == "resolved"
    assert out.decisions[1].resolved_entity_id == out.entities[0].entity_id
    assert len(out.entities) == 1
