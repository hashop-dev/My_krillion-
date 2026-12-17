"""Unit tests for Phase C 6-factor Daily Challenge diversity selection and controlled fallbacks."""

from __future__ import annotations

from rocket_ingestion.models.daily_puzzle import DailyPuzzleSelectionItem
from rocket_ingestion.processors.daily_puzzle_publisher import (
    derive_prompt_template_fingerprint,
    select_seven_diverse_questions_with_fallbacks,
)


def _item(
    idx: int,
    *,
    category: str,
    prompt: str,
    difficulty: int = 3,
    answer_count: int = 5,
    rarity_tiers: list[str] | None = None,
) -> DailyPuzzleSelectionItem:
    return DailyPuzzleSelectionItem(
        position=1,
        db_question_id=f"00000000-0000-4000-8000-{idx:012d}",
        question_revision=1,
        content_hash=f"{idx:064x}",
        category=category,
        difficulty=difficulty,
        prompt=prompt,
        rarity_tier="COMMON",
        points=15,
        template_fingerprint=derive_prompt_template_fingerprint(prompt),
        answer_count=answer_count,
        rarity_tiers=rarity_tiers or ["COMMON", "UNCOMMON", "RARE"],
    )


def test_phase_c_selects_seven_distinct_categories_and_templates_deterministically() -> None:
    eligible = [
        _item(1, category="geography", prompt="Name a landlocked country in Europe", difficulty=3),
        _item(2, category="geography", prompt="Name a sovereign island nation", difficulty=1),
        _item(3, category="science", prompt="Name a noble gas on the periodic table", difficulty=1),
        _item(4, category="space", prompt="Name a moon of Jupiter", difficulty=3),
        _item(5, category="nature", prompt="Name a flightless bird", difficulty=1),
        _item(6, category="history", prompt="Name a Roman emperor", difficulty=1),
        _item(7, category="technology", prompt="Name a web browser", difficulty=1),
        _item(8, category="arts_and_culture", prompt="Name a painting by Vincent van Gogh", difficulty=3),
        _item(9, category="human_achievements", prompt="Name a Nobel Prize category", difficulty=1),
    ]

    sel_a, _rat_a, relaxed_a = select_seven_diverse_questions_with_fallbacks(
        eligible=eligible,
        puzzle_date="2026-12-17",
    )
    sel_b, _rat_b, relaxed_b = select_seven_diverse_questions_with_fallbacks(
        eligible=eligible,
        puzzle_date="2026-12-17",
    )

    assert [s.db_question_id for s in sel_a] == [s.db_question_id for s in sel_b]
    assert len({s.category for s in sel_a}) == 7
    assert len({s.template_fingerprint for s in sel_a}) == 7
    assert relaxed_a == []
    assert relaxed_b == []


def test_phase_c_controlled_fallback_reports_relaxed_category_constraint() -> None:
    # Only 2 categories available across 8 eligible questions -> must still pick 7 distinct IDs
    # and explicitly report category_diversity_relaxed.
    eligible = [
        _item(i, category="geography" if i <= 4 else "science", prompt=f"Unique prompt number {i}")
        for i in range(1, 9)
    ]
    selected, _rationale, relaxed = select_seven_diverse_questions_with_fallbacks(
        eligible=eligible,
        puzzle_date="2026-12-18",
    )
    assert len(selected) == 7
    assert len({s.db_question_id for s in selected}) == 7
    assert any("category_diversity_relaxed" in r for r in relaxed)
