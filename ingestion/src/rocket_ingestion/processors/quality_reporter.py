"""Content-quality reporting across candidates, aliases, difficulty, rarity, and licenses (D4-B)."""

from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime

from rocket_ingestion.models.alias_candidate import AliasCandidate
from rocket_ingestion.models.curation import (
    ContentQualityReport,
    DifficultyClassification,
    RarityAssignment,
)
from rocket_ingestion.models.question_candidate import (
    QuestionCandidate,
    QuestionReviewItem,
)


def build_quality_report(
    *,
    collection_run_id: str,
    candidates: list[QuestionCandidate],
    aliases: list[AliasCandidate],
    difficulties: dict[str, DifficultyClassification],
    rarities: dict[str, RarityAssignment],
    review_items: list[QuestionReviewItem],
) -> ContentQualityReport:
    """Computes distribution and quality flags without auto-approving any content."""
    total = len(candidates)
    validated = sum(1 for c in candidates if c.validation_status == "validated")
    awaiting = sum(1 for c in candidates if c.editorial_status == "pending_review")
    rejected = sum(1 for c in candidates if c.validation_status == "rejected")

    aliases_by_q: dict[str, list[AliasCandidate]] = {}
    for al in aliases:
        aliases_by_q.setdefault(al.question_id, []).append(al)

    missing_aliases = sum(1 for c in candidates if len(aliases_by_q.get(c.question_id, [])) == 0)
    aliases_pending = sum(1 for al in aliases if al.review_status == "pending_review")

    diff_dist = Counter(
        difficulties[c.question_id].difficulty if c.question_id in difficulties else "unclassified"
        for c in candidates
    )
    rarity_dist = Counter(
        (rarities[c.question_id].tier_code or "unresolved")
        if c.question_id in rarities
        else "unassigned"
        for c in candidates
    )
    cat_dist = Counter(c.category for c in candidates)
    src_dist = Counter(ev.source for c in candidates for ev in c.evidence[:1])

    dup_count = sum(1 for r in review_items if r.category == "duplicate_question")
    lic_exclusions = sum(1 for r in review_items if r.category == "licensing_issue")

    warnings: list[str] = []
    if total > 0:
        for cat, count in sorted(cat_dist.items()):
            cat_rejected = sum(
                1 for c in candidates if c.category == cat and c.validation_status == "rejected"
            )
            if cat_rejected / count > 0.3:
                warnings.append(
                    f"Low-quality category {cat!r}: {cat_rejected}/{count} candidates rejected"
                )
        if total >= 5:
            subj_counts = Counter(c.subject_entity_id for c in candidates)
            for subj_id, scount in subj_counts.items():
                if scount / total > 0.5:
                    warnings.append(
                        f"Overrepresented subject entity {subj_id}: {scount}/{total} candidates"
                    )

    return ContentQualityReport(
        collection_run_id=collection_run_id,
        generated_at=datetime.now(UTC),
        total_candidates=total,
        validated_candidates=validated,
        awaiting_editorial_approval=awaiting,
        rejected_candidates=rejected,
        missing_aliases_count=missing_aliases,
        alias_candidates_awaiting_review=aliases_pending,
        difficulty_distribution=dict(sorted(diff_dist.items())),
        rarity_distribution=dict(sorted(rarity_dist.items())),
        duplicate_count=dup_count,
        category_distribution=dict(sorted(cat_dist.items())),
        source_distribution=dict(sorted(src_dist.items())),
        license_exclusions_count=lic_exclusions,
        warnings=warnings,
    )
