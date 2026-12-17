"""Conservative entity resolution using external IDs, redirects, exact labels, and RapidFuzz candidate generation."""

from __future__ import annotations

from dataclasses import dataclass

from rapidfuzz import fuzz

from rocket_ingestion.models.entity_candidate import EntityCandidate
from rocket_ingestion.models.normalized_record import (
    NormalizedEntityRecord,
    compute_deterministic_entity_id,
)
from rocket_ingestion.models.resolution_result import CandidateMatch, ResolutionDecision


@dataclass
class ResolutionOutput:
    """Result of resolving a batch of `EntityCandidate` instances."""

    entities: list[NormalizedEntityRecord]
    decisions: list[ResolutionDecision]


class EntityResolver:
    """
    Conservative entity resolver:
    1. Exact matching of stable external identifiers (`wikidata_qid`, `gbif_taxon_key`).
    2. Verified source redirects/merges.
    3. Exact `(normalized_label, locale, entity_type)` match.
    4. RapidFuzz candidate generation (surfaced for human review, NEVER auto-merged).
    """

    def __init__(
        self,
        *,
        existing_entities: list[NormalizedEntityRecord] | None = None,
        fuzzy_candidate_threshold: float = 85.0,
    ) -> None:
        self.fuzzy_candidate_threshold = fuzzy_candidate_threshold
        self._by_qid: dict[str, NormalizedEntityRecord] = {}
        self._by_gbif: dict[str, NormalizedEntityRecord] = {}
        self._by_label_key: dict[tuple[str, str, str], list[NormalizedEntityRecord]] = {}
        self._entities_by_id: dict[str, NormalizedEntityRecord] = {}

        for entity in existing_entities or []:
            self._index_entity(entity)

    def _index_entity(self, entity: NormalizedEntityRecord) -> None:
        self._entities_by_id[entity.entity_id] = entity
        qid = entity.external_ids.get("wikidata_qid")
        if qid:
            self._by_qid[qid] = entity
        gbif = entity.external_ids.get("gbif_taxon_key")
        if gbif:
            self._by_gbif[gbif] = entity
        key = (entity.normalized_label, entity.locale, entity.entity_type)
        bucket = self._by_label_key.setdefault(key, [])
        if all(existing.entity_id != entity.entity_id for existing in bucket):
            bucket.append(entity)

    def resolve_batch(self, candidates: list[EntityCandidate]) -> ResolutionOutput:
        decisions: list[ResolutionDecision] = []

        for cand in candidates:
            decision = self._resolve_one(cand)
            decisions.append(decision)

        return ResolutionOutput(
            entities=sorted(self._entities_by_id.values(), key=lambda e: e.entity_id),
            decisions=decisions,
        )

    def _resolve_one(self, cand: EntityCandidate) -> ResolutionDecision:
        if not cand.canonical_label or not cand.normalized_label:
            return ResolutionDecision(
                candidate_id=cand.candidate_id,
                source=cand.source,
                source_record_id=cand.source_record_id,
                status="invalid_source_record",
                confidence=0.0,
                reason="Candidate lacks a valid canonical_label",
            )

        # 0. Redirect / deprecated identifier handling
        if cand.redirect is not None:
            if cand.redirect.is_deprecated and not cand.redirect.to_id:
                return ResolutionDecision(
                    candidate_id=cand.candidate_id,
                    source=cand.source,
                    source_record_id=cand.source_record_id,
                    status="ambiguous_needs_review",
                    confidence=0.2,
                    reason=cand.redirect.reason,
                    supporting_evidence=[f"deprecated:{cand.redirect.from_id}"],
                )
            if cand.redirect.to_id:
                target = self._by_qid.get(cand.redirect.to_id)
                if target is not None:
                    self._merge_source_into_entity(target, cand)
                    return ResolutionDecision(
                        candidate_id=cand.candidate_id,
                        source=cand.source,
                        source_record_id=cand.source_record_id,
                        status="resolved",
                        resolved_entity_id=target.entity_id,
                        confidence=0.95,
                        reason=f"Resolved via verified redirect {cand.redirect.from_id} -> {cand.redirect.to_id}",
                        supporting_evidence=[f"redirect:{cand.redirect.from_id}->{cand.redirect.to_id}"],
                        candidate_matches=[
                            CandidateMatch(
                                entity_id=target.entity_id,
                                canonical_label=target.canonical_label,
                                entity_type=target.entity_type,
                                locale=target.locale,
                                match_method="redirect",
                                similarity_score=100.0,
                            )
                        ],
                    )
                return ResolutionDecision(
                    candidate_id=cand.candidate_id,
                    source=cand.source,
                    source_record_id=cand.source_record_id,
                    status="unresolved",
                    confidence=0.4,
                    reason=f"Redirect target {cand.redirect.to_id} not present in current entity index",
                    supporting_evidence=[f"redirect_target_missing:{cand.redirect.to_id}"],
                )

        # 1. Exact stable external ID match
        qid = cand.external_ids.get("wikidata_qid")
        if qid and qid in self._by_qid:
            existing = self._by_qid[qid]
            if existing.entity_type != cand.entity_type:
                return ResolutionDecision(
                    candidate_id=cand.candidate_id,
                    source=cand.source,
                    source_record_id=cand.source_record_id,
                    status="ambiguous_needs_review",
                    resolved_entity_id=existing.entity_id,
                    confidence=0.3,
                    reason=(
                        f"Conflicting entity_type for {qid}: "
                        f"existing={existing.entity_type!r} vs incoming={cand.entity_type!r}"
                    ),
                    supporting_evidence=[f"qid_conflict:{qid}"],
                    candidate_matches=[
                        CandidateMatch(
                            entity_id=existing.entity_id,
                            canonical_label=existing.canonical_label,
                            entity_type=existing.entity_type,
                            locale=existing.locale,
                            match_method="external_id",
                            similarity_score=100.0,
                        )
                    ],
                )
            self._merge_source_into_entity(existing, cand)
            return ResolutionDecision(
                candidate_id=cand.candidate_id,
                source=cand.source,
                source_record_id=cand.source_record_id,
                status="resolved",
                resolved_entity_id=existing.entity_id,
                confidence=1.0,
                reason=f"Exact external identifier match on wikidata_qid={qid}",
                supporting_evidence=[f"wikidata_qid:{qid}"],
                candidate_matches=[
                    CandidateMatch(
                        entity_id=existing.entity_id,
                        canonical_label=existing.canonical_label,
                        entity_type=existing.entity_type,
                        locale=existing.locale,
                        match_method="external_id",
                        similarity_score=100.0,
                    )
                ],
            )

        gbif = cand.external_ids.get("gbif_taxon_key")
        if gbif and gbif in self._by_gbif:
            existing = self._by_gbif[gbif]
            self._merge_source_into_entity(existing, cand)
            return ResolutionDecision(
                candidate_id=cand.candidate_id,
                source=cand.source,
                source_record_id=cand.source_record_id,
                status="resolved",
                resolved_entity_id=existing.entity_id,
                confidence=1.0,
                reason=f"Exact external identifier match on gbif_taxon_key={gbif}",
                supporting_evidence=[f"gbif_taxon_key:{gbif}"],
            )

        # 2. Exact normalized label + locale + entity_type match (only when external IDs don't conflict)
        label_key = (cand.normalized_label, cand.locale, cand.entity_type)
        exact_label_matches = self._by_label_key.get(label_key, [])
        if exact_label_matches:
            # Never silently merge two distinct QIDs just because labels match!
            conflicting_qids = [
                m
                for m in exact_label_matches
                if qid
                and m.external_ids.get("wikidata_qid")
                and m.external_ids.get("wikidata_qid") != qid
            ]
            if conflicting_qids:
                return ResolutionDecision(
                    candidate_id=cand.candidate_id,
                    source=cand.source,
                    source_record_id=cand.source_record_id,
                    status="ambiguous_needs_review",
                    confidence=0.45,
                    reason=(
                        f"Exact label/type match ({cand.canonical_label!r}, {cand.entity_type!r}) "
                        f"has conflicting Wikidata QIDs ({qid} vs "
                        f"{conflicting_qids[0].external_ids.get('wikidata_qid')})"
                    ),
                    supporting_evidence=["homonym_or_distinct_qid"],
                    candidate_matches=[
                        CandidateMatch(
                            entity_id=m.entity_id,
                            canonical_label=m.canonical_label,
                            entity_type=m.entity_type,
                            locale=m.locale,
                            match_method="exact_label",
                            similarity_score=100.0,
                        )
                        for m in conflicting_qids
                    ],
                )

            if len(exact_label_matches) == 1 and not qid:
                target = exact_label_matches[0]
                self._merge_source_into_entity(target, cand)
                return ResolutionDecision(
                    candidate_id=cand.candidate_id,
                    source=cand.source,
                    source_record_id=cand.source_record_id,
                    status="resolved",
                    resolved_entity_id=target.entity_id,
                    confidence=0.9,
                    reason="Exact normalized label + locale + entity_type match",
                    supporting_evidence=[f"exact_label:{cand.normalized_label}"],
                )

        # 3. RapidFuzz candidate generation (flagged for human review, NEVER auto-merged)
        fuzzy_matches: list[CandidateMatch] = []
        for existing in self._entities_by_id.values():
            if existing.locale != cand.locale:
                continue
            score = float(fuzz.token_set_ratio(cand.normalized_label, existing.normalized_label))
            if score >= self.fuzzy_candidate_threshold:
                fuzzy_matches.append(
                    CandidateMatch(
                        entity_id=existing.entity_id,
                        canonical_label=existing.canonical_label,
                        entity_type=existing.entity_type,
                        locale=existing.locale,
                        match_method="rapidfuzz_candidate",
                        similarity_score=round(score, 2),
                    )
                )

        if fuzzy_matches and not qid:
            return ResolutionDecision(
                candidate_id=cand.candidate_id,
                source=cand.source,
                source_record_id=cand.source_record_id,
                status="ambiguous_needs_review",
                confidence=0.5,
                reason="Missing stable external ID with RapidFuzz candidate match(es); requires human review",
                supporting_evidence=["rapidfuzz_candidate_generated"],
                candidate_matches=sorted(fuzzy_matches, key=lambda m: -m.similarity_score),
            )

        # 4. If missing external ID and no match, mark unresolved unless it has a stable QID
        if not cand.external_ids:
            return ResolutionDecision(
                candidate_id=cand.candidate_id,
                source=cand.source,
                source_record_id=cand.source_record_id,
                status="unresolved",
                confidence=0.3,
                reason="Candidate lacks stable external identifiers (e.g. wikidata_qid)",
                supporting_evidence=["missing_external_ids"],
            )

        # 5. Create new canonical entity
        entity_id = compute_deterministic_entity_id(
            locale=cand.locale,
            entity_type=cand.entity_type,
            normalized_label=cand.normalized_label,
            external_ids=cand.external_ids,
        )
        new_entity = NormalizedEntityRecord(
            entity_id=entity_id,
            canonical_label=cand.canonical_label,
            normalized_label=cand.normalized_label,
            locale=cand.locale,
            entity_type=cand.entity_type,
            description=cand.description,
            external_ids=dict(cand.external_ids),
            alternative_labels=list(cand.alternative_labels),
            properties=dict(cand.properties),
            source_references=[cand.source_reference],
            resolution_status="resolved",
            confidence=1.0,
            provenance_notes=[
                f"Created from {cand.source}:{cand.source_record_id}"
                + (
                    f" (similar-label candidates noted: {len(fuzzy_matches)})"
                    if fuzzy_matches
                    else ""
                )
            ],
        )
        self._index_entity(new_entity)
        return ResolutionDecision(
            candidate_id=cand.candidate_id,
            source=cand.source,
            source_record_id=cand.source_record_id,
            status="resolved",
            resolved_entity_id=entity_id,
            confidence=1.0,
            reason="New canonical entity created with stable external identifier",
            supporting_evidence=[f"new_entity:{entity_id}"],
            candidate_matches=fuzzy_matches,
        )

    @staticmethod
    def _merge_source_into_entity(entity: NormalizedEntityRecord, cand: EntityCandidate) -> None:
        existing_raw_ids = {ref.raw_record_id for ref in entity.source_references}
        if cand.source_reference.raw_record_id not in existing_raw_ids:
            entity.source_references.append(cand.source_reference)
        if cand.canonical_label != entity.canonical_label and cand.canonical_label not in entity.alternative_labels:
            entity.alternative_labels.append(cand.canonical_label)
        for label in cand.alternative_labels:
            if label not in entity.alternative_labels and label != entity.canonical_label:
                entity.alternative_labels.append(label)
