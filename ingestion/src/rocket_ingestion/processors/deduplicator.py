"""Duplicate detection across source records, entities, labels, and lexical records (D3)."""

from __future__ import annotations

from collections import defaultdict

from rocket_ingestion.models.duplicate_result import DuplicateGroup, DuplicateReport
from rocket_ingestion.models.entity_candidate import EntityCandidate
from rocket_ingestion.models.normalized_record import (
    NormalizedEntityRecord,
    NormalizedLexicalRecord,
)
from rocket_ingestion.models.resolution_result import ResolutionDecision


def detect_and_merge_duplicates(
    *,
    collection_run_id: str,
    candidates: list[EntityCandidate],
    decisions: list[ResolutionDecision],
    entities: list[NormalizedEntityRecord],
    lexical_records: list[NormalizedLexicalRecord],
) -> tuple[list[NormalizedEntityRecord], list[NormalizedLexicalRecord], DuplicateReport]:
    """
    Detects duplicates across four dimensions while preserving full source provenance:
    A. Duplicate source records: (source, source_record_id)
    B. Duplicate entities: multiple records resolving to the same entity_id
    C. Duplicate labels: same (normalized_label, locale) across distinct entities or multiple labels per entity
    D. Duplicate lexical records: repeated WordNet synsets / lemma sets
    """
    report = DuplicateReport(collection_run_id=collection_run_id)

    # A. Duplicate source records (candidates)
    by_source_rec: dict[tuple[str, str], list[EntityCandidate]] = defaultdict(list)
    for cand in candidates:
        by_source_rec[(cand.source, cand.source_record_id)].append(cand)

    for (source, source_record_id), group in sorted(by_source_rec.items()):
        if len(group) > 1:
            report.source_record_duplicates.append(
                DuplicateGroup(
                    category="duplicate_source_record",
                    duplicate_key=f"{source}:{source_record_id}",
                    primary_id=group[0].candidate_id,
                    member_ids=[c.candidate_id for c in group],
                    retained_source_records=[c.source_reference.raw_record_id for c in group],
                    notes=f"Repeated source record {source}:{source_record_id} across {len(group)} inputs",
                )
            )

    # B. Duplicate entities (multiple candidates resolving to same entity_id)
    decisions_by_entity: dict[str, list[ResolutionDecision]] = defaultdict(list)
    for dec in decisions:
        if dec.status == "resolved" and dec.resolved_entity_id:
            decisions_by_entity[dec.resolved_entity_id].append(dec)

    for entity_id, dec_group in sorted(decisions_by_entity.items()):
        if len(dec_group) > 1:
            report.entity_duplicates.append(
                DuplicateGroup(
                    category="duplicate_entity",
                    duplicate_key=entity_id,
                    primary_id=entity_id,
                    member_ids=[d.candidate_id for d in dec_group],
                    retained_source_records=[
                        f"{d.source}:{d.source_record_id}" for d in dec_group
                    ],
                    notes=f"{len(dec_group)} source candidates resolved into canonical entity {entity_id}",
                )
            )

    # C. Duplicate / shared labels
    by_norm_label: dict[tuple[str, str], list[NormalizedEntityRecord]] = defaultdict(list)
    for entity in entities:
        by_norm_label[(entity.normalized_label, entity.locale)].append(entity)
        if entity.alternative_labels:
            # Record multi-label provenance on the same entity
            distinct_labels = sorted({entity.canonical_label, *entity.alternative_labels})
            if len(distinct_labels) > 1:
                report.label_duplicates.append(
                    DuplicateGroup(
                        category="duplicate_label",
                        duplicate_key=f"entity_aliases:{entity.entity_id}",
                        primary_id=entity.entity_id,
                        member_ids=distinct_labels,
                        retained_source_records=[
                            f"{ref.source}:{ref.source_record_id}" for ref in entity.source_references
                        ],
                        notes="Multiple source labels consolidated onto one canonical entity",
                    )
                )

    for (norm_label, locale), ent_group in sorted(by_norm_label.items()):
        if len(ent_group) > 1:
            report.label_duplicates.append(
                DuplicateGroup(
                    category="duplicate_label",
                    duplicate_key=f"{locale}:{norm_label}",
                    primary_id=ent_group[0].entity_id,
                    member_ids=[e.entity_id for e in ent_group],
                    retained_source_records=[
                        f"{ref.source}:{ref.source_record_id}"
                        for e in ent_group
                        for ref in e.source_references
                    ],
                    notes=f"Homonym/shared label {norm_label!r} ({locale}) across {len(ent_group)} distinct entities",
                )
            )

    # D. Duplicate lexical records (WordNet)
    deduped_lexical_map: dict[tuple[str, str], NormalizedLexicalRecord] = {}
    lexical_groups: dict[tuple[str, str], list[NormalizedLexicalRecord]] = defaultdict(list)

    for lex in lexical_records:
        key = (lex.part_of_speech, lex.synset_offset)
        lexical_groups[key].append(lex)
        if key not in deduped_lexical_map:
            deduped_lexical_map[key] = lex.model_copy(deep=True)
        else:
            existing_lex = deduped_lexical_map[key]
            seen_raw = {ref.raw_record_id for ref in existing_lex.source_references}
            for ref in lex.source_references:
                if ref.raw_record_id not in seen_raw:
                    existing_lex.source_references.append(ref)
                    seen_raw.add(ref.raw_record_id)

    for (pos, offset), lex_group in sorted(lexical_groups.items()):
        if len(lex_group) > 1:
            report.lexical_duplicates.append(
                DuplicateGroup(
                    category="duplicate_lexical_record",
                    duplicate_key=f"{pos}:{offset}",
                    primary_id=lex_group[0].record_id,
                    member_ids=[l.record_id for l in lex_group],
                    retained_source_records=[
                        ref.raw_record_id for l in lex_group for ref in l.source_references
                    ],
                    notes=f"Repeated WordNet synset {pos}:{offset} merged with provenance retained",
                )
            )

    deduped_lexical = sorted(deduped_lexical_map.values(), key=lambda r: (r.part_of_speech, r.synset_offset))
    return entities, deduped_lexical, report
