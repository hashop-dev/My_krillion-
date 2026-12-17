"""Entity candidate models generated during D3 normalization prior to resolution."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from rocket_ingestion.models.normalized_record import SourceReference


class RedirectMapping(BaseModel):
    """Represents a verified source identifier redirect/merge or deprecation."""

    model_config = ConfigDict(frozen=True)

    source: str
    from_id: str
    to_id: str | None = None
    is_deprecated: bool = False
    reason: str


class EntityCandidate(BaseModel):
    """Normalized candidate awaiting conservative entity resolution & conflict detection."""

    candidate_id: str
    source: str
    source_record_id: str
    canonical_label: str
    normalized_label: str
    locale: str
    entity_type: str
    description: str | None = None
    external_ids: dict[str, str] = Field(default_factory=dict)
    alternative_labels: list[str] = Field(default_factory=list)
    properties: dict[str, Any] = Field(default_factory=dict)
    redirect: RedirectMapping | None = None
    source_reference: SourceReference
    validation_issues: list[str] = Field(default_factory=list)
