"""Common collector interface shared by all independent source adapters."""

from __future__ import annotations

import uuid
from abc import ABC, abstractmethod
from datetime import UTC, datetime

from rocket_ingestion import __version__ as COLLECTOR_VERSION
from rocket_ingestion.models.collection_metadata import (
    CollectionRequest,
    CollectionRunResult,
    LicenseMetadata,
)


def generate_run_id(source: str) -> str:
    """Generates a deterministic-format UTC timestamped collection run identifier."""
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    return f"{source}_{stamp}_{uuid.uuid4().hex[:8]}"


class BaseCollector(ABC):
    """
    Abstract collector contract.
    Each source adapter is self-contained and must not depend on any other adapter.
    """

    collector_version: str = COLLECTOR_VERSION

    @property
    @abstractmethod
    def source_name(self) -> str:
        """Canonical source identifier (e.g. 'wikidata', 'wordnet')."""

    @property
    @abstractmethod
    def source_version(self) -> str:
        """Source dataset/API version identifier."""

    @property
    @abstractmethod
    def license_metadata(self) -> LicenseMetadata:
        """Machine-readable license and attribution metadata for this source."""

    @abstractmethod
    def collect(self, request: CollectionRequest) -> CollectionRunResult:
        """Executes a bounded, checkpointed collection run and returns summary metadata."""
