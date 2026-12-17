"""Models for D5-C3 Daily Challenge assembly, diversity selection, and publication."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class DailyPuzzleSelectionItem(BaseModel):
    """One selected question slot (position 1..7) in a Daily Challenge."""

    position: int = Field(ge=1, le=7)
    db_question_id: str
    question_revision: int = Field(ge=1)
    content_hash: str
    category: str
    difficulty: int = Field(ge=1, le=5)
    prompt: str
    rarity_tier: str
    points: int = Field(ge=0)
    template_fingerprint: str = ""
    answer_count: int = Field(default=1, ge=1)
    rarity_tiers: list[str] = Field(default_factory=list)


class DailyPuzzleAssemblyReport(BaseModel):
    """Auditable preview, publication, or inspection report for a UTC Daily Challenge."""

    puzzle_date: str
    daily_puzzle_id: str | None = None
    status: Literal["preview", "published", "already_published", "rejected"]
    score_version_id: str
    score_version_name: str
    rules_version: str = "v1"
    content_hash: str | None = None
    selected_questions: list[DailyPuzzleSelectionItem] = Field(default_factory=list)
    category_distribution: dict[str, int] = Field(default_factory=dict)
    difficulty_distribution: dict[str, int] = Field(default_factory=dict)
    rarity_distribution: dict[str, int] = Field(default_factory=dict)
    diversity_metrics: dict[str, int] = Field(default_factory=dict)
    relaxed_constraints: list[str] = Field(default_factory=list)
    rationale: str = ""
    blockers: list[str] = Field(default_factory=list)
    published_at: datetime | None = None
