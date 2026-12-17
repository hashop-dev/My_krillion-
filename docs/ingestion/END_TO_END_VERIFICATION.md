# Rocket — End-to-End Verification & Operational Guide (D5-D)

**Milestone:** Phase 4 — D5-D (End-to-End Verification and Content Integrity)

---

## 1. Complete Architecture & Execution Flow

1. **Collection (D2):** `collect wikidata | wordnet` → immutable raw JSON snapshots under `ingestion/staging/raw/<source>/<run_id>/`.
2. **Normalization, Resolution & Deduplication (D3):** `process --run-id <id>` → `staging/normalized/<id>/` & `staging/review/<id>/`.
3. **Fact Extraction, Question Generation & Validation (D4-A):** `build-question-candidates --run-id <id>` → `staging/facts/<id>/` & `staging/questions/<id>/`.
4. **Alias, Difficulty, Rarity & Editorial Approval (D4-B / D5-C1):** `generate-alias-candidates`, `classify-difficulty`, `create-score-version`, `assign-rarity`, `export-editorial-review`, `review-decision`, `readiness-report`.
5. **Database Import (D5-B):** `import-db` (strictly as `rocket_importer`) → `public.{data_sources,entities,questions,question_revisions,question_answers,accepted_aliases,score_versions,rarity_scores}`.
6. **Score-Version Approval & Activation (D5-C2):** `approve-score-version` (writes `.approval_report.json` with `config_sha256`) → `activate-score-version` (`draft` → `active`).
7. **Daily Puzzle Publication (D5-C3):** `assemble-daily-puzzle --date YYYY-MM-DD` → `public.daily_puzzles` + 7 `public.puzzle_questions`, validated by Migration `0005` triggers.
8. **Runtime Gameplay (M3B-1..7):** Express 5 backend (`server/`) connects as `rocket_api` (`SELECT`-only on content/scoring/puzzle tables).

---

## 2. Environment & Local Database Setup

- `server/.env`: `DATABASE_URL` (`rocket_api`), `CREDENTIAL_HMAC_PEPPER`.
- `ingestion/.env`: `IMPORTER_DATABASE_URL` (`rocket_importer`), `WIKIDATA_USER_AGENT`.
- Local Supabase: `npx supabase start` (applies Migrations `0001`–`0006`).

---

## 3. Reproducible Local Demonstration Workflow

```bash
cd ingestion
uv run python -m rocket_ingestion.cli collect wordnet --wordnet-path tests/fixtures/wordnet_sample --run-id demo_wn
uv run python -m rocket_ingestion.cli process --run-id demo_wn
uv run python -m rocket_ingestion.cli readiness-report --run-id <run_id> --score-version <sv>
uv run python -m rocket_ingestion.cli import-db --run-id <run_id> --score-version <sv> --mode daily --dry-run
uv run python -m rocket_ingestion.cli assemble-daily-puzzle --date 2026-12-25 --score-version <sv> --dry-run
```

---

## 4. Verification & Test Commands

```bash
# Ingestion (Ruff + Mypy + Pytest)
cd ingestion && uv run ruff check src tests && uv run mypy src && uv run pytest -v

# Backend (Typecheck + Build + Vitest unit/integration/concurrency)
cd server && npm run typecheck && npm run build && npm test
```

---

## 5. Security Boundaries & Known Limitations

- `rocket_importer` has `SELECT, INSERT, UPDATE` on the 10 content/scoring/puzzle tables and zero access to player/gameplay tables.
- `rocket_api` has `SELECT`-only on content/scoring/puzzle tables and `SELECT, INSERT, UPDATE` on runtime player/session tables.
- RLS is enabled on all 17 `public` tables; `anon` and `authenticated` have zero direct table privileges.
- Published `daily_puzzles`, `puzzle_questions`, `score_versions` (`active`/`frozen`), and approved `question_revisions` are protected by Migration `0005` immutability triggers.
- **Limitation:** Current `data_sources` + `accepted_aliases.source_id` schema associates one primary `data_sources` row per imported unit, while all `evidence[]` records are preserved as sorted JSON in `question_answers.evidence`.
