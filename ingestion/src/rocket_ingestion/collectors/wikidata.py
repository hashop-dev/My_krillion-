"""Wikidata Query Service (WDQS) collector using keyset QID pagination."""

from __future__ import annotations

import logging
import re
from datetime import UTC, datetime
from typing import Any

from pydantic import ValidationError

from rocket_ingestion.clients.http_client import HttpClientError, RateLimitedHttpClient
from rocket_ingestion.collectors.base import BaseCollector, generate_run_id
from rocket_ingestion.models.collection_metadata import (
    BatchRecord,
    CheckpointState,
    CollectionErrorRecord,
    CollectionManifest,
    CollectionRequest,
    CollectionRunResult,
    LicenseMetadata,
)
from rocket_ingestion.models.source_record import (
    RawWikidataRecord,
    compute_deterministic_record_id,
)
from rocket_ingestion.storage.manifest import (
    load_checkpoint,
    load_manifest,
    save_checkpoint,
    save_manifest,
)
from rocket_ingestion.storage.raw_store import RawStore

QID_PATTERN = re.compile(r"^Q[1-9][0-9]*$")

WIKIDATA_SCOPES: dict[str, dict[str, str]] = {
    "countries": {
        "instance_of_qid": "Q6256",
        "description": "Sovereign states / countries",
    },
    "chemical_elements": {
        "instance_of_qid": "Q11344",
        "description": "Chemical elements",
    },
    "planets": {
        "instance_of_qid": "Q634",
        "description": "Planets",
    },
}


def build_wikidata_sparql_query(
    *,
    instance_of_qid: str,
    last_qid_num: int,
    limit: int,
) -> str:
    """
    Constructs a bounded keyset-paginated SPARQL query.
    Uses numeric QID cursor (`?qidNum > last_qid_num`) instead of OFFSET so edits
    during pagination cannot silently skip or shift records.
    """
    if not QID_PATTERN.match(instance_of_qid):
        raise ValueError(f"Invalid Wikidata QID for scope: {instance_of_qid!r}")
    if last_qid_num < 0:
        raise ValueError("last_qid_num must be >= 0")
    if limit <= 0 or limit > 500:
        raise ValueError("limit must be between 1 and 500")

    return f"""
SELECT ?item ?qidNum ?itemLabel ?itemDescription ?instanceOfLabel ?iso2 ?elementSymbol ?gbifId WHERE {{
  ?item wdt:P31 wd:{instance_of_qid} .
  BIND(xsd:integer(SUBSTR(STR(?item), 33)) AS ?qidNum)
  FILTER(?qidNum > {last_qid_num})
  OPTIONAL {{ ?item wdt:P297 ?iso2 . }}
  OPTIONAL {{ ?item wdt:P246 ?elementSymbol . }}
  OPTIONAL {{ ?item wdt:P846 ?gbifId . }}
  BIND(wd:{instance_of_qid} AS ?instanceOf)
  SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en". }}
}}
ORDER BY ?qidNum
LIMIT {limit}
""".strip()


def _extract_qid(uri_or_qid: str) -> str:
    if QID_PATTERN.match(uri_or_qid):
        return uri_or_qid
    candidate = uri_or_qid.rsplit("/", 1)[-1]
    return candidate


def _binding_value(binding: dict[str, Any], key: str) -> str | None:
    raw = binding.get(key)
    if isinstance(raw, dict):
        val = raw.get("value")
        return str(val).strip() if val is not None else None
    return None


class WikidataCollector(BaseCollector):
    """Collects bounded, structured entity records from the Wikidata SPARQL endpoint."""

    def __init__(
        self,
        *,
        http_client: RateLimitedHttpClient,
        endpoint_url: str = "https://query.wikidata.org/sparql",
        logger: logging.Logger | None = None,
    ) -> None:
        self._http = http_client
        self._endpoint_url = endpoint_url
        self._logger = logger or logging.getLogger("rocket_ingestion.wikidata")

    @property
    def source_name(self) -> str:
        return "wikidata"

    @property
    def source_version(self) -> str:
        return "wdqs-live"

    @property
    def license_metadata(self) -> LicenseMetadata:
        return LicenseMetadata(
            license_id="CC0-1.0",
            license_name="Creative Commons CC0 1.0 Universal Public Domain Dedication",
            license_url="https://creativecommons.org/publicdomain/zero/1.0/",
            attribution="Wikidata contributors (CC0 1.0 Public Domain)",
            commercial_use_permitted=True,
        )

    def _resolve_instance_of_qid(self, request: CollectionRequest) -> str:
        if request.scope == "custom":
            if not request.custom_instance_of_qid or not QID_PATTERN.match(
                request.custom_instance_of_qid
            ):
                raise ValueError(
                    "custom_instance_of_qid must be a valid QID (e.g. Q6256) when scope='custom'"
                )
            return request.custom_instance_of_qid

        scope_def = WIKIDATA_SCOPES.get(request.scope)
        if not scope_def:
            valid = ", ".join(sorted([*WIKIDATA_SCOPES.keys(), "custom"]))
            raise ValueError(f"Unsupported Wikidata scope {request.scope!r}. Valid: {valid}")
        return scope_def["instance_of_qid"]

    def collect(self, request: CollectionRequest) -> CollectionRunResult:
        instance_of_qid = self._resolve_instance_of_qid(request)
        run_id = request.collection_run_id or generate_run_id(self.source_name)
        store = RawStore(request.output_dir, self.source_name, run_id)

        if request.dry_run:
            preview_query = build_wikidata_sparql_query(
                instance_of_qid=instance_of_qid,
                last_qid_num=0,
                limit=min(request.batch_size, request.max_records),
            )
            self._logger.info(
                "Wikidata dry-run preview prepared",
                extra={"extra_fields": {"scope": request.scope, "query": preview_query}},
            )
            return CollectionRunResult(
                collection_run_id=run_id,
                source=self.source_name,
                run_dir=store.run_dir,
                manifest_path=None,
                record_count=0,
                duplicate_count=0,
                error_count=0,
                status="dry_run",
            )

        store.initialize(resume=request.resume)
        existing_checkpoint = load_checkpoint(store.checkpoint_path) if request.resume else None

        if request.resume and store.manifest_path.exists():
            manifest = load_manifest(store.manifest_path)
            manifest.status = "in_progress"
        else:
            manifest = CollectionManifest(
                collection_run_id=run_id,
                source=self.source_name,
                source_version=self.source_version,
                collector_version=self.collector_version,
                status="in_progress",
                started_at=datetime.now(UTC),
                scope={
                    "scope": request.scope,
                    "instance_of_qid": instance_of_qid,
                    "batch_size": request.batch_size,
                    "max_records": request.max_records,
                },
                license_metadata=self.license_metadata,
            )

        last_qid_num = (
            int(existing_checkpoint.cursor.get("last_qid_num", 0))
            if existing_checkpoint
            else 0
        )
        batch_index = existing_checkpoint.batches_completed if existing_checkpoint else 0

        try:
            while manifest.record_count < request.max_records:
                remaining = request.max_records - manifest.record_count
                batch_limit = min(request.batch_size, remaining)
                sparql = build_wikidata_sparql_query(
                    instance_of_qid=instance_of_qid,
                    last_qid_num=last_qid_num,
                    limit=batch_limit,
                )
                request_params = {
                    "query": sparql,
                    "format": "json",
                    "cursor_last_qid_num": last_qid_num,
                    "limit": batch_limit,
                }

                try:
                    payload = self._http.get_json(
                        self._endpoint_url,
                        params={"query": sparql, "format": "json"},
                        headers={"Accept": "application/sparql-results+json"},
                    )
                except HttpClientError as exc:
                    err_entry = CollectionErrorRecord(
                        timestamp=datetime.now(UTC),
                        stage="fetch_batch",
                        batch_index=batch_index,
                        error_type=type(exc).__name__,
                        message=str(exc),
                    )
                    manifest.failed_batches.append(err_entry)
                    manifest.errors.append(err_entry)
                    manifest.status = "failed"
                    manifest.completed_at = datetime.now(UTC)
                    save_manifest(store.manifest_path, manifest)
                    return CollectionRunResult(
                        collection_run_id=run_id,
                        source=self.source_name,
                        run_dir=store.run_dir,
                        manifest_path=store.manifest_path,
                        record_count=manifest.record_count,
                        duplicate_count=manifest.duplicate_count,
                        error_count=len(manifest.errors),
                        status=manifest.status,
                    )

                results_obj = payload.get("results")
                bindings = results_obj.get("bindings") if isinstance(results_obj, dict) else None
                if not isinstance(bindings, list):
                    err_entry = CollectionErrorRecord(
                        timestamp=datetime.now(UTC),
                        stage="parse_batch",
                        batch_index=batch_index,
                        error_type="MalformedSparqlResponse",
                        message="Missing or invalid 'results.bindings' list in WDQS payload",
                    )
                    manifest.failed_batches.append(err_entry)
                    manifest.errors.append(err_entry)
                    manifest.status = "failed"
                    manifest.completed_at = datetime.now(UTC)
                    save_manifest(store.manifest_path, manifest)
                    return CollectionRunResult(
                        collection_run_id=run_id,
                        source=self.source_name,
                        run_dir=store.run_dir,
                        manifest_path=store.manifest_path,
                        record_count=manifest.record_count,
                        duplicate_count=manifest.duplicate_count,
                        error_count=len(manifest.errors),
                        status=manifest.status,
                    )

                if len(bindings) == 0:
                    break

                batch_written = 0
                highest_qid_in_batch = last_qid_num
                retrieved_at = datetime.now(UTC)

                for binding in bindings:
                    if not isinstance(binding, dict):
                        manifest.errors.append(
                            CollectionErrorRecord(
                                timestamp=datetime.now(UTC),
                                stage="parse_record",
                                batch_index=batch_index,
                                error_type="InvalidBindingType",
                                message="SPARQL binding entry is not a JSON object",
                            )
                        )
                        continue

                    item_uri = _binding_value(binding, "item") or ""
                    qid = _extract_qid(item_uri)
                    if not QID_PATTERN.match(qid):
                        manifest.errors.append(
                            CollectionErrorRecord(
                                timestamp=datetime.now(UTC),
                                stage="validate_record",
                                batch_index=batch_index,
                                source_record_id=item_uri or None,
                                error_type="InvalidQid",
                                message=f"Invalid Wikidata QID: {item_uri!r}",
                            )
                        )
                        continue

                    qid_num = int(qid[1:])
                    highest_qid_in_batch = max(highest_qid_in_batch, qid_num)

                    label_en = _binding_value(binding, "itemLabel")
                    if not label_en or label_en == qid:
                        manifest.errors.append(
                            CollectionErrorRecord(
                                timestamp=datetime.now(UTC),
                                stage="validate_record",
                                batch_index=batch_index,
                                source_record_id=qid,
                                error_type="MissingEnglishLabel",
                                message=f"Record {qid} lacks an English label",
                            )
                        )
                        continue

                    external_ids: dict[str, str] = {"wikidata_qid": qid}
                    iso2 = _binding_value(binding, "iso2")
                    if iso2:
                        external_ids["iso_3166_1_alpha2"] = iso2
                    gbif_id = _binding_value(binding, "gbifId")
                    if gbif_id:
                        external_ids["gbif_taxon_id"] = gbif_id

                    properties: dict[str, Any] = {"instance_of_qid": instance_of_qid}
                    element_symbol = _binding_value(binding, "elementSymbol")
                    if element_symbol:
                        properties["chemical_symbol"] = element_symbol

                    try:
                        record = RawWikidataRecord(
                            record_id=compute_deterministic_record_id(self.source_name, qid),
                            source_record_id=qid,
                            source_version=self.source_version,
                            collection_run_id=run_id,
                            retrieved_at=retrieved_at,
                            license_id=self.license_metadata.license_id,
                            qid=qid,
                            label_en=label_en,
                            description_en=_binding_value(binding, "itemDescription"),
                            entity_type=_binding_value(binding, "instanceOfLabel") or instance_of_qid,
                            external_ids=external_ids,
                            properties=properties,
                            source_uri=f"https://www.wikidata.org/wiki/{qid}",
                            raw_payload=binding,
                            request_metadata={
                                "batch_index": batch_index,
                                "scope": request.scope,
                                "cursor_last_qid_num": last_qid_num,
                            },
                        )
                    except ValidationError as exc:
                        manifest.errors.append(
                            CollectionErrorRecord(
                                timestamp=datetime.now(UTC),
                                stage="validate_record",
                                batch_index=batch_index,
                                source_record_id=qid,
                                error_type="ValidationError",
                                message=str(exc),
                            )
                        )
                        continue

                    if store.write_record(record):
                        batch_written += 1
                        manifest.record_count += 1
                    else:
                        manifest.duplicate_count += 1

                if highest_qid_in_batch <= last_qid_num:
                    # Safety guard against non-advancing cursor
                    break

                last_qid_num = highest_qid_in_batch
                manifest.successful_batches.append(
                    BatchRecord(
                        batch_index=batch_index,
                        record_count=batch_written,
                        request_params=request_params,
                        completed_at=datetime.now(UTC),
                    )
                )
                batch_index += 1

                checkpoint = CheckpointState(
                    source=self.source_name,
                    collection_run_id=run_id,
                    cursor={"last_qid_num": last_qid_num},
                    batches_completed=batch_index,
                    records_collected=manifest.record_count,
                    updated_at=datetime.now(UTC),
                )
                manifest.checkpoint = checkpoint
                save_checkpoint(store.checkpoint_path, checkpoint)
                save_manifest(store.manifest_path, manifest)

                if len(bindings) < batch_limit:
                    break

            manifest.status = (
                "completed_with_errors" if manifest.errors else "completed"
            )
            manifest.completed_at = datetime.now(UTC)
            save_manifest(store.manifest_path, manifest)

            return CollectionRunResult(
                collection_run_id=run_id,
                source=self.source_name,
                run_dir=store.run_dir,
                manifest_path=store.manifest_path,
                record_count=manifest.record_count,
                duplicate_count=manifest.duplicate_count,
                error_count=len(manifest.errors),
                status=manifest.status,
            )
        except Exception as exc:
            manifest.status = "failed"
            manifest.completed_at = datetime.now(UTC)
            manifest.errors.append(
                CollectionErrorRecord(
                    timestamp=datetime.now(UTC),
                    stage="unexpected",
                    batch_index=batch_index,
                    error_type=type(exc).__name__,
                    message=str(exc),
                )
            )
            save_manifest(store.manifest_path, manifest)
            raise
