# Rocket — Daily Puzzle Assembly & Publication (D5-C3)

**Milestone:** Phase 4 — D5-C3 (Complete Daily Puzzle Assembly and Publication)

---

## 1. End-to-End Publication Workflow

Implemented in [daily_puzzle_publisher.py](file:///c:/Users/harsh/Desktop/My_krillion-/ingestion/src/rocket_ingestion/processors/daily_puzzle_publisher.py):
1. **Role & Date Validation:** Requires `rocket_importer` (`current_user == 'rocket_importer'`) and strict UTC calendar date `YYYY-MM-DD`.
2. **Idempotency:** If `public.daily_puzzles` already has a `'published'` row for `puzzle_date`, returns `status = "already_published"` without overwriting.
3. **Score-Version Integrity:** Verifies `ScoreVersionRecord.status == "approved"`, `ScoreVersionApprovalReport.config_sha256`, and DB `public.score_versions` (`mode = 'daily'`, `status = 'active'`, matching `tier_config`).
4. **Eligibility & Deterministic Diversity Selection:** Queries PostgreSQL for approved `questions` + `question_revisions` + `question_answers` + `rarity_scores` matching `score_version_id` and `expected_content_hashes` (optionally cross-checked with D5-C1 `evaluate_content_readiness`). Rejects if `< 7` eligible questions exist. Otherwise deterministically selects 7 distinct questions maximizing category & difficulty diversity with `sha256(puzzle_date + content_hash)` tie-breaking.
5. **Transactional Publication:** Inserts `daily_puzzles (status='draft')`, 7 `puzzle_questions (position 1..7)`, and updates `daily_puzzles.status = 'published'`, `published_at = clock_timestamp()`. Migration `0005`'s deferred constraint trigger (`daily_puzzles_require_seven_questions_trg`) validates all 7 positions at `COMMIT`.

---

## 2. CLI Usage

```bash
uv run python -m rocket_ingestion.cli assemble-daily-puzzle --date 2026-12-18 --score-version v1 --dry-run
uv run python -m rocket_ingestion.cli assemble-daily-puzzle --date 2026-12-18 --score-version v1
uv run python -m rocket_ingestion.cli inspect-daily-puzzle --date 2026-12-18
```
