"""Local Princeton WordNet 3.1 lexical database collector."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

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
    RawLexicalRecord,
    WordNetRelation,
    compute_deterministic_record_id,
)
from rocket_ingestion.storage.manifest import (
    load_checkpoint,
    load_manifest,
    save_checkpoint,
    save_manifest,
)
from rocket_ingestion.storage.raw_store import RawStore

PosCode = Literal["n", "v", "a", "s", "r"]

POS_FILES: dict[str, tuple[str, PosCode]] = {
    "noun": ("data.noun", "n"),
    "verb": ("data.verb", "v"),
    "adj": ("data.adj", "a"),
    "adv": ("data.adv", "r"),
}

WORDNET_SCOPES: dict[str, list[str]] = {
    "all": ["noun", "verb", "adj", "adv"],
    "noun": ["noun"],
    "verb": ["verb"],
    "adj": ["adj"],
    "adv": ["adv"],
}

PRINCETON_WORDNET_NOTICE = (
    "WordNet Release 3.1. This software and database is being provided to you, the LICENSEE, "
    "by Princeton University under the following license. By obtaining, using and/or copying "
    "this software and database, you agree that you have read, understood, and will comply with "
    "these terms and conditions: Permission to use, copy, modify and distribute this software "
    "and database and its documentation for any purpose and without fee or royalty is hereby "
    "granted, provided that you agree to comply with the copyright notice and statements, "
    "including the disclaimer, and that the same appear on ALL copies of the software, "
    "database and documentation, including modifications that you make for internal use or "
    "for distribution. THIS SOFTWARE AND DATABASE IS PROVIDED 'AS IS' AND PRINCETON UNIVERSITY "
    "MAKES NO REPRESENTATIONS OR WARRANTIES, EXPRESS OR IMPLIED."
)


def parse_wordnet_data_line(line: str, expected_pos: PosCode) -> dict[str, object] | None:
    """
    Parses a single Princeton WordNet `data.<pos>` synset line.
    Returns None for copyright header lines (which begin with spaces).
    """
    if not line or line.startswith(" "):
        return None

    parts = line.rstrip("\r\n").split(" | ")
    if len(parts) < 2:
        raise ValueError(f"Malformed WordNet data line (missing gloss separator): {line[:80]!r}")

    data_part = parts[0].strip()
    gloss = " | ".join(parts[1:]).strip()
    tokens = data_part.split()
    if len(tokens) < 6:
        raise ValueError(f"Malformed WordNet data line (too few tokens): {line[:80]!r}")

    synset_offset = tokens[0]
    ss_type = tokens[2]
    if ss_type not in ("n", "v", "a", "s", "r"):
        raise ValueError(f"Unexpected WordNet ss_type {ss_type!r} for {synset_offset}")

    w_cnt = int(tokens[3], 16)
    idx = 4
    lemmas: list[str] = []
    for _ in range(w_cnt):
        if idx + 1 >= len(tokens):
            raise ValueError(f"Truncated lemma list in synset {synset_offset}")
        lemma = tokens[idx].replace("_", " ")
        lemmas.append(lemma)
        idx += 2

    if idx >= len(tokens):
        raise ValueError(f"Missing pointer count in synset {synset_offset}")
    p_cnt = int(tokens[idx])
    idx += 1

    relations: list[WordNetRelation] = []
    for _ in range(p_cnt):
        if idx + 3 >= len(tokens):
            raise ValueError(f"Truncated pointer list in synset {synset_offset}")
        relations.append(
            WordNetRelation(
                pointer_symbol=tokens[idx],
                target_offset=tokens[idx + 1],
                target_pos=tokens[idx + 2],
                source_target_indices=tokens[idx + 3],
            )
        )
        idx += 4

    pos_out: PosCode = "s" if ss_type == "s" else expected_pos
    return {
        "synset_offset": synset_offset,
        "part_of_speech": pos_out,
        "lemmas": lemmas,
        "gloss": gloss,
        "relations": relations,
        "raw_line": line.rstrip("\r\n"),
    }


class WordNetCollector(BaseCollector):
    """Collects raw lexical synsets from a local Princeton WordNet 3.1 distribution."""

    def __init__(self, *, logger: logging.Logger | None = None) -> None:
        self._logger = logger or logging.getLogger("rocket_ingestion.wordnet")

    @property
    def source_name(self) -> str:
        return "wordnet"

    @property
    def source_version(self) -> str:
        return "3.1"

    @property
    def license_metadata(self) -> LicenseMetadata:
        return LicenseMetadata(
            license_id="Princeton-WordNet-3.1",
            license_name="Princeton WordNet License",
            license_url="https://wordnet.princeton.edu/license-and-commercial-use",
            attribution="Princeton University 'About WordNet.' WordNet. Princeton University. 2010.",
            commercial_use_permitted=True,
            notice_text=PRINCETON_WORDNET_NOTICE,
        )

    def _resolve_dict_dir(self, wordnet_path: Path | None) -> Path:
        if wordnet_path is None:
            raise ValueError("wordnet_path is required for the WordNet collector")
        if not wordnet_path.exists():
            raise FileNotFoundError(f"WordNet path does not exist: {wordnet_path}")

        dict_dir = wordnet_path / "dict" if (wordnet_path / "dict").is_dir() else wordnet_path
        required = [filename for filename, _ in POS_FILES.values()]
        missing = [name for name in required if not (dict_dir / name).is_file()]
        if missing:
            raise FileNotFoundError(
                f"WordNet directory {dict_dir} is missing required files: {', '.join(missing)}"
            )

        self._verify_version(wordnet_path, dict_dir)
        return dict_dir

    def _verify_version(self, root_path: Path, dict_dir: Path) -> None:
        candidates = [
            root_path / "README",
            root_path / "LICENSE",
            dict_dir / "data.noun",
        ]
        for candidate in candidates:
            if candidate.is_file():
                head = candidate.read_text(encoding="utf-8", errors="replace")[:4096]
                if "3.1" in head:
                    return
        raise ValueError(
            f"Unable to verify Princeton WordNet version 3.1 in {root_path}. "
            "Only verified WordNet 3.1 distributions are supported."
        )

    def collect(self, request: CollectionRequest) -> CollectionRunResult:
        if request.scope not in WORDNET_SCOPES:
            valid = ", ".join(sorted(WORDNET_SCOPES.keys()))
            raise ValueError(f"Unsupported WordNet scope {request.scope!r}. Valid: {valid}")

        dict_dir = self._resolve_dict_dir(request.wordnet_path)
        run_id = request.collection_run_id or generate_run_id(self.source_name)
        store = RawStore(request.output_dir, self.source_name, run_id)

        if request.dry_run:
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
                    "wordnet_path": str(request.wordnet_path),
                    "batch_size": request.batch_size,
                    "max_records": request.max_records,
                },
                license_metadata=self.license_metadata,
            )

        pos_keys = WORDNET_SCOPES[request.scope]
        start_pos_idx = (
            int(existing_checkpoint.cursor.get("pos_index", 0)) if existing_checkpoint else 0
        )
        start_line_num = (
            int(existing_checkpoint.cursor.get("line_number", 0)) if existing_checkpoint else 0
        )
        batch_index = existing_checkpoint.batches_completed if existing_checkpoint else 0
        batch_written = 0

        for pos_idx in range(start_pos_idx, len(pos_keys)):
            if manifest.record_count >= request.max_records:
                break

            pos_key = pos_keys[pos_idx]
            filename, default_pos = POS_FILES[pos_key]
            file_path = dict_dir / filename
            resume_line = start_line_num if pos_idx == start_pos_idx else 0

            with open(file_path, encoding="utf-8", errors="replace") as handle:
                for line_num, line in enumerate(handle, start=1):
                    if line_num <= resume_line:
                        continue
                    if manifest.record_count >= request.max_records:
                        break

                    try:
                        parsed = parse_wordnet_data_line(line, default_pos)
                    except ValueError as exc:
                        manifest.errors.append(
                            CollectionErrorRecord(
                                timestamp=datetime.now(UTC),
                                stage="parse_record",
                                batch_index=batch_index,
                                source_record_id=f"{filename}:{line_num}",
                                error_type="MalformedWordNetLine",
                                message=str(exc),
                            )
                        )
                        continue

                    if parsed is None:
                        continue

                    synset_id = f"{parsed['part_of_speech']}:{parsed['synset_offset']}"
                    record = RawLexicalRecord(
                        record_id=compute_deterministic_record_id(self.source_name, synset_id),
                        source_record_id=synset_id,
                        source_version=self.source_version,
                        collection_run_id=run_id,
                        retrieved_at=datetime.now(UTC),
                        license_id=self.license_metadata.license_id,
                        synset_offset=str(parsed["synset_offset"]),
                        part_of_speech=parsed["part_of_speech"],  # type: ignore[arg-type]
                        lemmas=parsed["lemmas"],  # type: ignore[arg-type]
                        gloss=str(parsed["gloss"]),
                        relations=parsed["relations"],  # type: ignore[arg-type]
                        raw_payload={
                            "file": filename,
                            "line_number": line_num,
                            "line": parsed["raw_line"],
                        },
                        request_metadata={
                            "scope": request.scope,
                            "file": filename,
                            "line_number": line_num,
                        },
                    )

                    if store.write_record(record):
                        manifest.record_count += 1
                        batch_written += 1
                    else:
                        manifest.duplicate_count += 1

                    if batch_written >= request.batch_size:
                        manifest.successful_batches.append(
                            BatchRecord(
                                batch_index=batch_index,
                                record_count=batch_written,
                                request_params={"file": filename, "up_to_line": line_num},
                                completed_at=datetime.now(UTC),
                            )
                        )
                        batch_index += 1
                        batch_written = 0
                        checkpoint = CheckpointState(
                            source=self.source_name,
                            collection_run_id=run_id,
                            cursor={"pos_index": pos_idx, "line_number": line_num},
                            batches_completed=batch_index,
                            records_collected=manifest.record_count,
                            updated_at=datetime.now(UTC),
                        )
                        manifest.checkpoint = checkpoint
                        save_checkpoint(store.checkpoint_path, checkpoint)
                        save_manifest(store.manifest_path, manifest)

        if batch_written > 0:
            manifest.successful_batches.append(
                BatchRecord(
                    batch_index=batch_index,
                    record_count=batch_written,
                    request_params={"scope": request.scope},
                    completed_at=datetime.now(UTC),
                )
            )

        manifest.status = "completed_with_errors" if manifest.errors else "completed"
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
