"""Stage 1-3 raw record loader and source-specific normalizer for D3."""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError

from rocket_ingestion.models.collection_metadata import CollectionManifest
from rocket_ingestion.models.entity_candidate import EntityCandidate, RedirectMapping
from rocket_ingestion.models.normalized_record import (
    NormalizedLexicalRecord,
    SourceReference,
)
from rocket_ingestion.models.source_record import RawLexicalRecord, RawWikidataRecord
from rocket_ingestion.processors.text_normalizer import (
    normalize_comparison_key,
    normalize_display_label,
    normalize_source_identifier,
    validate_utf8_text,
)
from rocket_ingestion.storage.manifest import load_manifest


@dataclass
class NormalizationBatchResult:
    """Output of loading and normalizing a D2 raw collection run."""

    collection_run_id: str
    source: str
    manifest: CollectionManifest
    entity_candidates: list[EntityCandidate]
    lexical_records: list[NormalizedLexicalRecord]
    invalid_records: list[dict[str, str]]


def load_raw_run_manifest(raw_root: Path, source: str, run_id: str) -> tuple[Path, CollectionManifest]:
    """Validates that the raw collection run directory and manifest exist and are usable."""
    run_dir = raw_root / source / run_id
    if not run_dir.is_dir():
        raise FileNotFoundError(f"Raw collection run directory does not exist: {run_dir}")

    manifest_path = run_dir / "manifest.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Raw collection manifest missing: {manifest_path}")

    manifest = load_manifest(manifest_path)
    if manifest.status not in ("completed", "completed_with_errors"):
        raise ValueError(
            f"Raw collection run {run_id!r} has status {manifest.status!r}; "
            "only 'completed' or 'completed_with_errors' runs can be normalized."
        )
    return run_dir, manifest


def normalize_raw_run(
    *,
    raw_root: Path,
    source: str,
    run_id: str,
    limit: int | None = None,
) -> NormalizationBatchResult:
    """
    Loads immutable D2 raw JSON files from `raw_root/<source>/<run_id>/records/`
    and transforms them into `EntityCandidate` (Wikidata) or `NormalizedLexicalRecord` (WordNet).
    Never modifies raw source files.
    """
    run_dir, manifest = load_raw_run_manifest(raw_root, source, run_id)
    records_dir = run_dir / "records"
    if not records_dir.is_dir():
        raise FileNotFoundError(f"Raw records directory missing: {records_dir}")

    record_files = sorted(records_dir.glob("*.json"))
    if limit is not None:
        record_files = record_files[:limit]

    candidates: list[EntityCandidate] = []
    lexical_records: list[NormalizedLexicalRecord] = []
    invalid_records: list[dict[str, str]] = []

    for path in record_files:
        try:
            raw_bytes = path.read_bytes()
            raw_text = validate_utf8_text(raw_bytes)
            payload = json.loads(raw_text)
        except (UnicodeDecodeError, json.JSONDecodeError, OSError) as exc:
            invalid_records.append(
                {
                    "file": path.name,
                    "error_type": type(exc).__name__,
                    "message": str(exc),
                }
            )
            continue

        if source == "wikidata":
            try:
                wd = RawWikidataRecord.model_validate(payload)
                normalized_qid = normalize_source_identifier("wikidata", wd.qid)
                canonical_label = normalize_display_label(wd.label_en)
                normalized_label = normalize_comparison_key(canonical_label, locale="en")
                entity_type = normalize_comparison_key(wd.entity_type or "entity", locale="en")
                description = (
                    normalize_display_label(wd.description_en)
                    if wd.description_en
                    else None
                )
            except (ValidationError, ValueError) as exc:
                invalid_records.append(
                    {
                        "file": path.name,
                        "error_type": type(exc).__name__,
                        "message": str(exc),
                    }
                )
                continue

            ext_ids = {k: normalize_display_label(v) for k, v in wd.external_ids.items()}
            ext_ids["wikidata_qid"] = normalized_qid

            redirect: RedirectMapping | None = None
            raw_redirect = wd.raw_payload.get("redirect_target_qid")
            is_deprecated = bool(wd.raw_payload.get("deprecated", False))
            if isinstance(raw_redirect, str) and raw_redirect.strip():
                try:
                    target_qid = normalize_source_identifier("wikidata", raw_redirect)
                    redirect = RedirectMapping(
                        source="wikidata",
                        from_id=normalized_qid,
                        to_id=target_qid,
                        is_deprecated=is_deprecated,
                        reason="Source payload indicates Wikidata QID redirect/merge",
                    )
                except ValueError:
                    redirect = RedirectMapping(
                        source="wikidata",
                        from_id=normalized_qid,
                        to_id=None,
                        is_deprecated=True,
                        reason=f"Invalid redirect_target_qid in raw payload: {raw_redirect!r}",
                    )
            elif is_deprecated:
                redirect = RedirectMapping(
                    source="wikidata",
                    from_id=normalized_qid,
                    to_id=None,
                    is_deprecated=True,
                    reason="Source payload marked QID as deprecated",
                )

            raw_alt = wd.raw_payload.get("aliases_en", [])
            alt_labels: list[str] = []
            if isinstance(raw_alt, list):
                for item in raw_alt:
                    if isinstance(item, str) and item.strip():
                        alt_labels.append(normalize_display_label(item))

            candidates.append(
                EntityCandidate(
                    candidate_id=f"cand_{uuid.uuid5(uuid.NAMESPACE_DNS, f'{run_id}:{wd.record_id}').hex[:16]}",
                    source="wikidata",
                    source_record_id=normalized_qid,
                    canonical_label=canonical_label,
                    normalized_label=normalized_label,
                    locale="en",
                    entity_type=entity_type,
                    description=description,
                    external_ids=ext_ids,
                    alternative_labels=sorted(set(alt_labels)),
                    properties=dict(wd.properties),
                    redirect=redirect,
                    source_reference=SourceReference(
                        source="wikidata",
                        source_record_id=normalized_qid,
                        raw_record_id=wd.record_id,
                        collection_run_id=wd.collection_run_id,
                        source_version=wd.source_version,
                        license_id=wd.license_id,
                        source_uri=wd.source_uri,
                        retrieved_at=wd.retrieved_at,
                    ),
                )
            )

        elif source == "wordnet":
            try:
                wn = RawLexicalRecord.model_validate(payload)
                norm_id = normalize_source_identifier("wordnet", wn.source_record_id)
                lemmas = [normalize_display_label(lemma) for lemma in wn.lemmas]
                norm_lemmas = [normalize_comparison_key(lemma, locale="en") for lemma in lemmas]
                gloss = normalize_display_label(wn.gloss)
            except (ValidationError, ValueError) as exc:
                invalid_records.append(
                    {
                        "file": path.name,
                        "error_type": type(exc).__name__,
                        "message": str(exc),
                    }
                )
                continue

            lexical_records.append(
                NormalizedLexicalRecord(
                    record_id=wn.record_id,
                    synset_offset=wn.synset_offset,
                    part_of_speech=wn.part_of_speech,
                    lemmas=lemmas,
                    normalized_lemmas=norm_lemmas,
                    gloss=gloss,
                    relations=[rel.model_dump(mode="json") for rel in wn.relations],
                    locale="en",
                    source_version=wn.source_version,
                    record_classification="raw_lexical_record",
                    source_references=[
                        SourceReference(
                            source="wordnet",
                            source_record_id=norm_id,
                            raw_record_id=wn.record_id,
                            collection_run_id=wn.collection_run_id,
                            source_version=wn.source_version,
                            license_id=wn.license_id,
                            source_uri=None,
                            retrieved_at=wn.retrieved_at,
                        )
                    ],
                )
            )
        else:
            raise ValueError(f"Unsupported normalization source: {source!r}")

    return NormalizationBatchResult(
        collection_run_id=run_id,
        source=source,
        manifest=manifest,
        entity_candidates=candidates,
        lexical_records=lexical_records,
        invalid_records=invalid_records,
    )
