"""Duplicate detection models across source records, entities, labels, and lexical synsets."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

DuplicateCategory = Literal[
    "duplicate_source_record",
    "duplicate_entity",
    "duplicate_label",
    "duplicate_lexical_record",
]


class DuplicateGroup(BaseModel):
    """Represents two or more records sharing a duplicate key while retaining provenance."""

    category: DuplicateCategory
    duplicate_key: str
    primary_id: str
    member_ids: list[str] = Field(min_length=2)
    retained_source_records: list[str] = Field(default_factory=list)
    notes: str


class DuplicateReport(BaseModel):
    """Summary of all duplicate categories detected in a D3 processing run."""

    collection_run_id: str
    source_record_duplicates: list[DuplicateGroup] = Field(default_factory=list)
    entity_duplicates: list[DuplicateGroup] = Field(default_factory=list)
    label_duplicates: list[DuplicateGroup] = Field(default_factory=list)
    lexical_duplicates: list[DuplicateGroup] = Field(default_factory=list)

    @property
    def total_duplicate_groups(self) -> int:
        return (
            len(self.source_record_duplicates)
            + len(self.entity_duplicates)
            + len(self.label_duplicates)
            + len(self.lexical_duplicates)
        )
