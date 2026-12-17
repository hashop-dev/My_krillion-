# Rocket — Data Ingestion Pipeline Architecture (D1)

**Milestone:** Phase 4 — D1 (Data Ingestion Architecture & Source Selection)  
**Diagram:** [data_ingestion_architecture.mmd](file:///c:/Users/harsh/Desktop/My_krillion-/docs/ingestion/data_ingestion_architecture.mmd)

---

## 1. Architectural Principles

1. **Strict Separation of Staging and Production:** Raw source payloads, intermediate normalized JSON, and unapproved candidate questions live exclusively in staging storage (`data/staging/` or a future isolated staging schema)—never in Rocket's runtime gameplay tables until approved.
2. **Idempotent & Reproducible Stages:** Every stage reads deterministic inputs, stamps a `processing_version` and `content_hash`, and writes atomic outputs so failed runs can be retried cleanly without partial corruption.
3. **Provenance Before Publication:** Every `question_revisions`, `accepted_aliases`, and `question_answers` row imported into PostgreSQL traces back to a `data_sources` record with `license_id`, `dataset_version`, `source_url`, and `attribution`.
4. **Correctness != Rarity:** Answer validity is determined strictly by factual mappings (`question_answers`) and approved aliases (`accepted_aliases`). Rarity (`rarity_scores`) is curated independently.
5. **Least-Privilege Database Boundary:** The runtime backend role (`rocket_api`) retains **read-only (`SELECT`)** access to content/scoring tables. Ingestion uses a separate, out-of-band editorial/import role (`rocket_importer`, detailed in [DATABASE_IMPORT_STRATEGY.md](file:///c:/Users/harsh/Desktop/My_krillion-/docs/ingestion/DATABASE_IMPORT_STRATEGY.md)).

---

## 2. Thirteen-Stage Pipeline Specification

### Stage 1: Source Collection
- **Input:** Source collection config (SPARQL queries, GBIF taxon/license filters, local WordNet 3.1 archive).
- **Processing:** Fetch records via `httpx` (with compliant Wikimedia `User-Agent`, exponential backoff on `429`/`5xx`, token-bucket throttling) or read local versioned dumps. Enforce GBIF `license IN ('CC0_1_0', 'CC_BY_4_0')` at fetch time.
- **Output:** Immutable raw response payloads + collection manifest (`run_id`, `retrieved_at`, `source_url`, `dataset_version`, SHA-256 `checksum`).
- **Validation Rules:** HTTP 200; valid JSON/XML; non-empty payload; license header/field present and permitted.
- **Failure Handling:** Retry transient `429`/`503` honoring `Retry-After`; abort batch on `403` or license violation; log manifest failure without advancing.
- **Required Metadata:** `source_name`, `dataset_version`, `license_id`, `attribution`, `retrieved_at`, `checksum`.

### Stage 2: Raw Record Storage
- **Input:** Collected payloads and manifests from Stage 1.
- **Processing:** Write append-only raw artifacts to `staging/raw/<source>/<run_id>/` (compressed JSONL/Parquet) and register source metadata.
- **Output:** Immutable raw snapshot files indexed by `run_id` and `checksum`.
- **Validation Rules:** Checksum verification after write; no overwriting of existing `run_id` snapshots.
- **Failure Handling:** Atomic temp-file write + rename; clean up partial temp files on disk/write error.
- **Required Metadata:** `raw_artifact_path`, `sha256`, `record_count`.

### Stage 3: Data Normalization
- **Input:** Raw snapshots from Stage 2.
- **Processing:** Parse source-specific structures (Wikidata claims/labels, GBIF vernacular/scientific names, WordNet synsets) into a uniform intermediate entity/fact representation. Verify record-level vs. dataset-level licenses (rejecting any `CC_BY_NC_4_0` record).
- **Output:** Normalized intermediate entity & fact records (`staging/normalized/<run_id>.jsonl`).
- **Validation Rules:** Valid UTF-8; non-empty canonical label; valid `license_id`; valid external ID format (e.g., `^Q[1-9][0-9]*$`).
- **Failure Handling:** Quarantine malformed or non-compliant records into `staging/quarantine/<run_id>.jsonl` with reason code; continue valid records.
- **Required Metadata:** `processing_version`, `normalized_at`, `source_record_uri`.

### Stage 4: Entity Resolution
- **Input:** Normalized records from Stage 3 + snapshot of existing production `entities` (`entity_id`, `canonical_label`, `external_ids`).
- **Processing:** Match incoming records to existing entities via `external_ids.wikidata_qid` / `external_ids.gbif_taxon_key` first, then `(locale, entity_type, canonical_label)`. Flag potential collisions or ambiguous labels for disambiguation.
- **Output:** Resolved entity graph with `resolution_status` (`matched_existing`, `new_entity`, `ambiguous_needs_review`).
- **Validation Rules:** One external QID maps to at most one active `entity_id`; conflicting type/label pairs are flagged, never silently merged.
- **Failure Handling:** Route `ambiguous_needs_review` items to editorial disambiguation queue; block automated promotion.
- **Required Metadata:** `resolved_entity_id` (if matched), `external_ids`, `resolution_confidence`.

### Stage 5: Deduplication
- **Input:** Resolved entities/facts + existing production `questions`/`question_revisions`.
- **Processing:** Detect duplicate entities, duplicate answer mappings, exact prompt duplicates (`content_hash`), and near-duplicate prompts using `rapidfuzz` token-set similarity + `semantic_fingerprint`.
- **Output:** Deduplicated candidate pool with duplicate-check annotations.
- **Validation Rules:** Exact `content_hash` collision with existing approved revision -> reject/skip; high fuzzy similarity (`>= threshold`) -> flag for editorial check.
- **Failure Handling:** Record duplicate match reference (`duplicate_of_question_id`) and exclude exact duplicates from generation.
- **Required Metadata:** `content_hash`, `semantic_fingerprint`, `similarity_score`.

### Stage 6: Question Generation
- **Input:** Deduplicated factual records from Stage 5.
- **Processing:** Author original trivia prompts from structured templates or human-assisted drafting, ensuring zero copied copyrighted prose (never copying Wikipedia sentences). Assign `category`, `difficulty`, and `locale` (default `'en'`).
- **Output:** Candidate `StagingQuestionRecord` drafts (`validation_status = 'draft'`).
- **Validation Rules:** Prompt is original, unambiguous, single-answerable, <= configured prompt length, and backed by >=1 structured source reference.
- **Failure Handling:** Reject drafts missing provenance or failing template/originality checks.
- **Required Metadata:** `external_question_id`, `prompt_template_id` (or `author_type`), `processing_version`.

### Stage 7: Canonical Answer Identification
- **Input:** Candidate question drafts + resolved entities.
- **Processing:** Bind each candidate question to its primary canonical `entity_id` and `canonical_label` (and any additional valid `question_answers` entities if a prompt legitimately admits multiple distinct entities, though single-canonical-entity is preferred for clarity).
- **Output:** Question drafts with bound `question_answers` evidence and canonical entity.
- **Validation Rules:** At least one primary canonical entity; `evidence` string non-empty and citing verifiable claim/URL.
- **Failure Handling:** Hold drafts without defensible canonical evidence in `needs_evidence` state.
- **Required Metadata:** `canonical_answer`, `entity_id`, `evidence`.

### Stage 8: Alias Generation
- **Input:** Bound entities + Wikidata `also known as` + WordNet synsets + GBIF vernacular/binomial names.
- **Processing:** Generate candidate `accepted_aliases` (`alias_text`, `alias_type`), computing `normalized_alias` using Rocket's exact approved normalization pipeline (UTF-8, NFKC, trim, collapse internal whitespace, lowercase—no fuzzy stripping). Filter out overly broad, archaic, or colliding aliases.
- **Output:** Candidate alias list per entity (`approval_status = 'pending'`).
- **Validation Rules:** `1 <= code_points(normalized_alias) <= 200`; unique `(entity_id, locale, normalized_alias)`; no collision with unrelated active entities in the same question.
- **Failure Handling:** Drop invalid/empty aliases; flag cross-entity alias collisions for editorial review.
- **Required Metadata:** `alias_type`, `normalized_alias`, `source_id`.

### Stage 9: Answer Validation
- **Input:** Complete `StagingQuestionRecord` candidates (prompt + canonical answer + aliases + provenance).
- **Processing:** Run automated structural and behavioral dry-run checks: Pydantic schema validation, normalization round-trip on canonical label and all aliases, duplicate-alias detection, profanity/blocklist checks, and temporal-volatility checks.
- **Output:** Validated staging records (`validation_status = 'passed'` or `'failed'`).
- **Validation Rules:** All schema invariants, PostgreSQL `CHECK` constraints, and normalization rules pass cleanly.
- **Failure Handling:** Mark `validation_status = 'failed'` with structured `validation_errors[]`; block from editorial approval.
- **Required Metadata:** `validation_status`, `validation_errors`, `validated_at`.

### Stage 10: Rarity Curation
- **Input:** Validated questions and their `question_answers` mappings.
- **Processing:** Assign initial editorial rarity tier (`tier_code`), numeric `points`, `rationale`, and `source_kind = 'editorial'` under a target `score_version_id` (`unlimited` and/or `daily`).
- **Output:** Staging records enriched with `rarity_score` and `score_version` metadata.
- **Validation Rules:** `points >= 0`; `tier_code` exists in target `score_versions.tier_config`; rationale is non-empty.
- **Failure Handling:** Block import for any mapping missing an initial rarity assignment for its target mode.
- **Required Metadata:** `tier_code`, `points`, `rationale`, `score_kind`, `score_version_id`.

### Stage 11: Editorial Review
- **Input:** Validated, rarity-curated staging records (`staging/review/`).
- **Processing:** Human editor verifies factual accuracy (optionally cross-checking Wikipedia/primary references), prompt clarity, answer completeness, alias fairness, difficulty, and rarity tier.
- **Output:** Signed-off staging bundle (`editorial_approval_status = 'approved'` or `'rejected'`).
- **Validation Rules:** Explicit reviewer ID and timestamp; zero unresolved ambiguity flags.
- **Failure Handling:** Rejected items remain in staging with `rejection_reason` and never reach Stage 12.
- **Required Metadata:** `reviewed_by`, `reviewed_at`, `editorial_approval_status`.

### Stage 12: Database Import
- **Input:** Editorially approved staging bundle.
- **Processing:** `rocket_importer` executes a single atomic PostgreSQL transaction (or batch transaction per unit) inserting `data_sources`, `entities`, `accepted_aliases`, `questions`, `question_revisions`, `question_answers`, and `rarity_scores` (into `draft` score versions or pre-publication state).
- **Output:** Persisted PostgreSQL rows with `status = 'draft'` / `approval_status = 'pending'`.
- **Validation Rules:** Pre-flight dry-run checks; idempotent upsert/lookup on `data_sources` and `entities`; zero constraint violations.
- **Failure Handling:** Full transaction rollback on any error; record failed batch in import audit log for retry.
- **Required Metadata:** `import_batch_id`, `imported_at`, `importer_role`.

### Stage 13: Content Approval & Publication
- **Input:** Imported `draft` records in PostgreSQL.
- **Processing:** Editorial promotion step transitions `question_revisions.approved_at`, `questions.status = 'approved'`, `questions.current_revision`, `question_answers.approval_status = 'approved'`, `accepted_aliases.approval_status = 'approved'`, activates `score_versions`, and (for Daily Challenge) assigns 7 questions to `puzzle_questions` and transitions `daily_puzzles.status = 'published'` (validated by Migration `0005`'s deferred 7-question trigger).
- **Output:** Live, immutable playable content visible to `rocket_api`.
- **Validation Rules:** All Migration `0005` immutability and 7-question daily puzzle triggers satisfied.
- **Failure Handling:** Transaction rollback preserves `draft` state; published content is immutable (corrections require a new `question_revisions` revision).
- **Required Metadata:** `approved_by`, `approved_at`, `published_at`.

---

## 3. Python Technology Recommendations

| Tool | Purpose | Rationale |
|---|---|---|
| **Python 3.12+** | Pipeline runtime | Modern typing, `asyncio` improvements, long-term support. |
| **httpx** | HTTP client for Wikidata, Wikipedia, GBIF | Async/sync support, clean timeouts, custom `User-Agent` headers, HTTP/2. |
| **Pydantic v2** | Intermediate `StagingQuestionRecord` validation | Strict schema enforcement, JSON serialization, clear validation error reporting. |
| **polars** (optional/batch) | Large dump/tabular normalization (e.g., GBIF DwC-A, bulk exports) | Fast, memory-efficient columnar processing without Pandas overhead; plain Python + JSONL suffices for small API batches. |
| **rapidfuzz** | Near-duplicate prompt & alias candidate detection | Fast C++-backed Levenshtein/token-set matching for Stage 5 deduplication. |
| **psycopg (v3)** | PostgreSQL transactional import (`rocket_importer`) | Native PostgreSQL 16/17 support, parameterized SQL, clean transaction context managers. |
| **pytest** | Unit & pipeline integration testing | Standard, minimal, fast fixture-based testing for normalization, validation, and dry-run imports. |

**Explicitly Excluded:** Heavy workflow orchestrators (Airflow, Prefect, Celery), ORM layers (SQLAlchemy ORM) that obscure PostgreSQL `DEFERRABLE` constraints, and unvetted NLP/scraping frameworks. Simple CLI entrypoints per stage invoked sequentially or via cron/GitHub Actions are sufficient for D2+.
