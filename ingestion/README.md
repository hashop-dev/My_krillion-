# Rocket Data Ingestion (`ingestion/`)

**Phase 4 — Milestone D2: Python Data Collection Pipelines**

This package implements bounded, rate-limited, checkpointed data collectors and immutable raw-record storage for Rocket. It is strictly scoped to **source retrieval and raw provenance preservation**—no question generation, answer alias approval, rarity scoring, or database imports are performed here.

## 1. Installation

Requires **Python 3.12+** and [`uv`](https://docs.astral.sh/uv/):

```bash
cd ingestion
uv sync
```

## 2. Environment Configuration

Copy `.env.example` to `.env` if needed:

```bash
cp .env.example .env
```

Key variables:
- `INGESTION_OUTPUT_DIR` (default `staging/raw`)
- `WIKIDATA_USER_AGENT` (mandatory descriptive Wikimedia `User-Agent` with contact URL/email)
- `WIKIDATA_TIMEOUT_SECONDS`, `WIKIDATA_MAX_RETRIES`, `WIKIDATA_RATE_LIMIT_SECONDS`
- `WIKIDATA_BATCH_SIZE`, `WIKIDATA_MAX_RECORDS`
- `WORDNET_LOCAL_PATH` (local directory containing Princeton WordNet 3.1 `dict/` files)

Never commit `.env`, `staging/`, or `data/`.

## 3. Running Collectors

### Wikidata

```bash
uv run python -m rocket_ingestion.cli collect wikidata \
  --scope countries \
  --batch-size 25 \
  --max-records 50 \
  --rate-limit 1.0
```

Supported scopes: `countries` (`Q6256`), `chemical_elements` (`Q11344`), `planets` (`Q634`), or `custom --custom-qid Q...`.

Use `--dry-run` to preview the generated SPARQL query without making network requests.

### Princeton WordNet 3.1

```bash
uv run python -m rocket_ingestion.cli collect wordnet \
  --wordnet-path data/wordnet-3.1 \
  --scope noun \
  --batch-size 50 \
  --max-records 200
```

Supported scopes: `all`, `noun`, `verb`, `adj`, `adv`.

## 4. Output Directory Structure

```text
ingestion/staging/raw/
  wikidata/
    <collection_run_id>/
      records/<record_id>.json
      checkpoint.json
      manifest.json
  wordnet/
    <collection_run_id>/
      records/<record_id>.json
      checkpoint.json
      manifest.json
```

- **Deterministic Record IDs:** `sha256("<source>:<source_record_id>")[:32]`.
- **Atomic Writes:** Every record, checkpoint, and manifest is written to a temp file, `fsync`'d, and atomically replaced via `os.replace`.
- **Overwrite Protection:** Re-using an existing `--run-id` without `--resume` fails safely.

## 5. Checkpoint / Resume

Both collectors persist `checkpoint.json` atomically after each committed batch:
- **Wikidata:** Uses **keyset cursor pagination** (`?qidNum > last_qid_num ORDER BY ?qidNum`) rather than `OFFSET`, preventing skipped or shifted records if upstream entities change mid-run.
- **WordNet:** Tracks `(pos_index, line_number)`.

Resume an interrupted run with:

```bash
uv run python -m rocket_ingestion.cli collect wikidata --run-id <run_id> --resume
```

## 6. Retry & Rate-Limiting Strategy

`RateLimitedHttpClient` enforces sequential requests with a configurable minimum interval (`--rate-limit`), exponential backoff with jitter on HTTP `429`, `5xx`, timeouts, and network errors, and honors `Retry-After` headers when present.

## 7. Source Licensing & Attribution

- **Wikidata:** CC0 1.0 Public Domain.
- **Princeton WordNet 3.1:** Permissive Princeton WordNet License; the full copyright notice, `"AS IS"` warranty disclaimer, and attribution metadata are preserved in every `manifest.json` (`license_metadata.notice_text`). Collected WordNet records are marked `raw_lexical_record` and **must never** be auto-imported as approved Rocket answer aliases.

## 8. D3 Processing Commands (Normalization, Resolution, Deduplication)

Run individual D3 stages or the full pipeline on an existing D2 raw collection run:

```bash
uv run python -m rocket_ingestion.cli normalize --source wikidata --run-id <run_id>
uv run python -m rocket_ingestion.cli resolve --run-id <run_id>
uv run python -m rocket_ingestion.cli deduplicate --run-id <run_id>
uv run python -m rocket_ingestion.cli process --run-id <run_id>
```

Outputs are written atomically to:
- `ingestion/staging/normalized/<run_id>/{entities/,lexical_records/,duplicates.json,manifest.json}`
- `ingestion/staging/review/<run_id>/{unresolved.jsonl,ambiguous.jsonl,invalid.jsonl,manifest.json}`

Raw snapshots under `ingestion/staging/raw/` are never modified.

## 9. D4-A Question Generation & Validation Commands

```bash
uv run python -m rocket_ingestion.cli extract-facts --run-id <run_id>
uv run python -m rocket_ingestion.cli generate-questions --run-id <run_id>
uv run python -m rocket_ingestion.cli validate-questions --run-id <run_id>
uv run python -m rocket_ingestion.cli build-question-candidates --run-id <run_id>
```

Outputs are written atomically to `ingestion/staging/facts/<run_id>/`, `ingestion/staging/questions/<run_id>/`, and `ingestion/staging/review/<run_id>/question_review.jsonl`.

## 10. D4-B Alias Curation, Difficulty, Rarity & Quality Commands

```bash
uv run python -m rocket_ingestion.cli generate-alias-candidates --run-id <run_id>
uv run python -m rocket_ingestion.cli classify-difficulty --run-id <run_id>
uv run python -m rocket_ingestion.cli create-score-version --name v1 --tier-config '{"COMMON":10,"RARE":60}'
uv run python -m rocket_ingestion.cli assign-rarity --run-id <run_id> --score-version v1 --tier-code RARE
uv run python -m rocket_ingestion.cli quality-report --run-id <run_id>
uv run python -m rocket_ingestion.cli export-editorial-review --run-id <run_id>
uv run python -m rocket_ingestion.cli review-decision --run-id <run_id> --candidate-id <qid> --decision approve
```

## 11. D5-B Database Import (`rocket_importer` only)

Configure `IMPORTER_DATABASE_URL` in `.env` using the `rocket_importer` role, then run:

```bash
uv run python -m rocket_ingestion.cli import-db --run-id <run_id> --score-version v1 --mode unlimited --dry-run
uv run python -m rocket_ingestion.cli readiness-report --run-id <run_id> --score-version v1
uv run python -m rocket_ingestion.cli list-approved --run-id <run_id> --score-version v1
uv run python -m rocket_ingestion.cli validate-score-version --name v1 --run-id <run_id>
uv run python -m rocket_ingestion.cli approve-score-version --name v1 --reviewer-id lead-1 --run-id <run_id>
uv run python -m rocket_ingestion.cli activate-score-version --name v1 --mode unlimited --version-number 1
uv run python -m rocket_ingestion.cli assemble-daily-puzzle --date 2026-12-18 --score-version v1 --dry-run
uv run python -m rocket_ingestion.cli inspect-daily-puzzle --date 2026-12-18
```

## 12. Running Tests & Checks

```bash
uv run pytest
uv run mypy src
uv run ruff check src tests
```

All default tests run offline against recorded fixtures under `tests/fixtures/`.
