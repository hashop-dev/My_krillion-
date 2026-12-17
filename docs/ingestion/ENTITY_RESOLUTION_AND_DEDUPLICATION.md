# Rocket — Entity Resolution, Normalization & Deduplication (D3)

**Milestone:** Phase 4 — D3 (Data Normalization, Entity Resolution & Deduplication)

---

## 1. Normalization Rules

Implemented in [text_normalizer.py](file:///c:/Users/harsh/Desktop/My_krillion-/ingestion/src/rocket_ingestion/processors/text_normalizer.py) and [normalizer.py](file:///c:/Users/harsh/Desktop/My_krillion-/ingestion/src/rocket_ingestion/processors/normalizer.py):

- **UTF-8 Validation:** Rejects invalid UTF-8 byte sequences and unpaired surrogates (`validate_utf8_text`).
- **Display Labels (`normalize_display_label`):** Unicode NFKC + trim + collapse internal whitespace, preserving original casing, accents, and punctuation.
- **Comparison Keys (`normalize_comparison_key`):** Unicode NFKC + trim + collapse internal whitespace + locale-aware lowercase (`tr`/`az` dotted/dotless-I aware), preserving punctuation and accents.
- **Answer Alias Candidates (`normalize_answer_alias_candidate`):** Exact match to Rocket's approved runtime validation pipeline (1–200 Unicode code points, NFKC, trim, collapse whitespace, lowercase, zero aggressive stripping).
- **Source Identifiers (`normalize_source_identifier`):** Normalizes Wikidata URIs/lowercase QIDs to canonical `Q<digits>` and WordNet identifiers to `<pos>:<8-digit-offset>`.
- **WordNet Isolation:** WordNet synsets normalize to `NormalizedLexicalRecord` (`record_classification = "raw_lexical_record"`) and are **never** auto-converted into `NormalizedEntityRecord`s or approved answer aliases.

---

## 2. Canonical Entity Identity & External Identifiers

`NormalizedEntityRecord` ([normalized_record.py](file:///c:/Users/harsh/Desktop/My_krillion-/ingestion/src/rocket_ingestion/models/normalized_record.py)) anchors deterministic `entity_id` generation on:
1. `external_ids["wikidata_qid"]` (`sha256("wikidata:<QID>")[:32]`)
2. `external_ids["gbif_taxon_key"]` (`sha256("gbif:<key>")[:32]`)
3. Fallback `(locale, entity_type, normalized_label)` when no external ID is present.

Every entity retains a non-empty `source_references[]` list linking back to `(source, source_record_id, raw_record_id, collection_run_id, source_version, license_id, retrieved_at)`.

---

## 3. Conservative Entity Resolution

Implemented in [entity_resolver.py](file:///c:/Users/harsh/Desktop/My_krillion-/ingestion/src/rocket_ingestion/processors/entity_resolver.py) with strict priority order:
1. **Verified Redirects / Deprecations:** Resolves `redirect_target_qid` to the target entity if indexed, or flags `unresolved` / `ambiguous_needs_review` if missing or deprecated without a target.
2. **Exact External ID Match:** Matches `wikidata_qid` or `gbif_taxon_key`. Conflicting `entity_type` on the same QID is flagged `ambiguous_needs_review`.
3. **Exact `(normalized_label, locale, entity_type)`:** Never auto-merges two distinct QIDs whose labels happen to match.
4. **RapidFuzz Candidate Generation (`token_set_ratio >= 85.0`):** Used strictly to surface `CandidateMatch` hints for human review (`ambiguous_needs_review` when lacking a stable external ID)—**never** as proof of identity.

---

## 4. Deduplication & Conflict Detection

- **Deduplication ([deduplicator.py](file:///c:/Users/harsh/Desktop/My_krillion-/ingestion/src/rocket_ingestion/processors/deduplicator.py)):** Separately tracks:
  - `duplicate_source_record`: repeated `(source, source_record_id)`
  - `duplicate_entity`: multiple candidates resolving to the same `entity_id`
  - `duplicate_label`: consolidated alternative labels and homonyms across distinct entities
  - `duplicate_lexical_record`: repeated WordNet `(part_of_speech, synset_offset)` synsets (retaining all `source_references`)
- **Conflict Detection ([conflict_detector.py](file:///c:/Users/harsh/Desktop/My_krillion-/ingestion/src/rocket_ingestion/processors/conflict_detector.py)):** Classifies issues into `resolved`, `unresolved`, `ambiguous_needs_review`, `invalid_source_record`, and `duplicate_source_record`, writing deterministic JSONL queues (`unresolved.jsonl`, `ambiguous.jsonl`, `invalid.jsonl`) under `ingestion/staging/review/<collection_run_id>/`.

---

## 5. Deterministic Processing & Known Limitations
- Raw snapshots in `ingestion/staging/raw/` are strictly read-only.
- Re-running `process --run-id <id>` overwrites only `staging/normalized/<id>/` and `staging/review/<id>/` atomically with equivalent deterministic IDs and sorted JSONL outputs.
- **Limitations:** Cross-run global entity resolution against production PostgreSQL `entities` is deferred to D5 (database import/sync); D3 resolves within the supplied run/index without touching PostgreSQL.
