"""D3 data normalization, entity resolution, deduplication, and conflict detection."""

from rocket_ingestion.processors.conflict_detector import detect_conflicts
from rocket_ingestion.processors.deduplicator import detect_and_merge_duplicates
from rocket_ingestion.processors.entity_resolver import EntityResolver, ResolutionOutput
from rocket_ingestion.processors.normalizer import (
    NormalizationBatchResult,
    load_raw_run_manifest,
    normalize_raw_run,
)
from rocket_ingestion.processors.text_normalizer import (
    normalize_answer_alias_candidate,
    normalize_comparison_key,
    normalize_display_label,
    normalize_source_identifier,
    validate_utf8_text,
)

__all__ = [
    "EntityResolver",
    "NormalizationBatchResult",
    "ResolutionOutput",
    "detect_and_merge_duplicates",
    "detect_conflicts",
    "load_raw_run_manifest",
    "normalize_answer_alias_candidate",
    "normalize_comparison_key",
    "normalize_display_label",
    "normalize_raw_run",
    "normalize_source_identifier",
    "validate_utf8_text",
]
