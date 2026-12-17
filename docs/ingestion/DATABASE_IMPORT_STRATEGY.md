# Rocket — Database Import & Security Strategy (D1)

**Milestone:** Phase 4 — D1 (Data Ingestion Architecture & Source Selection)

---

## 1. Role Separation & Least-Privilege Security

Under Migration `0005` ([0005_immutability_triggers_and_rls.sql](file:///c:/Users/harsh/Desktop/My_krillion-/supabase/migrations/0005_immutability_triggers_and_rls.sql)):
- `rocket_api` (runtime Express backend + workers) has **only `SELECT`** privileges on the 10 content/scoring/puzzle tables (`data_sources`, `questions`, `question_revisions`, `entities`, `accepted_aliases`, `question_answers`, `score_versions`, `rarity_scores`, `daily_puzzles`, `puzzle_questions`).
- `rocket_api` must **never** be granted `INSERT` or `UPDATE` on content or scoring tables.

### Dedicated Editorial/Import Role (`rocket_importer`)
- **Provisioning (Future Migration + Out-of-Band Secret):** When D2/D3 import implementation begins, a dedicated role `rocket_importer` (`NOLOGIN`, `NOINHERIT`, `NOSUPERUSER`, `NOBYPASSRLS` in migrations; login password provisioned out-of-band per environment) will be granted:
  - `SELECT, INSERT, UPDATE` (no `DELETE`, no `TRUNCATE`) + explicit RLS policies on the 10 content, provenance, scoring, and daily-puzzle tables.
  - **Zero privileges** on runtime player/gameplay tables (`players`, `player_credentials`, `game_sessions`, `question_reservations`, `session_questions`, `submissions`, `idempotency_records`).
- Migrations `0001`–`0005` remain **unmodified** in D1; any `rocket_importer` role & policy grants will be introduced cleanly in a future Migration `0006`.

---

## 2. Staging vs. Production Boundary

| Layer | Storage | Mutability | Playable by `rocket_api`? |
|---|---|---|---|
| **Raw & Normalized Staging** | `staging/raw/`, `staging/normalized/`, `staging/review/` | Append-only / versioned | **No** (outside PostgreSQL runtime tables). |
| **Imported Drafts** | `questions(status='draft')`, `accepted_aliases(approval_status='pending')`, `question_answers(approval_status='pending')`, `score_versions(status='draft')`, `daily_puzzles(status='draft')` | Editable until approved/published | **No** (`rocket_api` queries filter `status = 'approved'` / `'published'` / `'active'`). |
| **Approved & Published** | `questions(status='approved')`, `question_revisions(approved_at IS NOT NULL)`, `score_versions(status IN ('active','frozen'))`, `daily_puzzles(status='published')` | **Immutable** (enforced by Migration `0005` triggers) | **Yes.** |

---

## 3. Transactional Import Order & Constraint Compliance

Every import batch executes inside a single PostgreSQL transaction (`BEGIN ... COMMIT`) in strict dependency order so all foreign keys, `DEFERRABLE INITIALLY DEFERRED` constraints, and Migration `0005` triggers are satisfied:

1. **Provenance (`data_sources`):** Resolve or insert `(name, dataset_version)` and verify `license_id` / `attribution`.
2. **Entities (`entities`):** Resolve existing `entity_id` via `external_ids` or `(locale, entity_type, canonical_label)`, or insert new `active` entity.
3. **Aliases (`accepted_aliases`):** Insert new `(entity_id, locale, normalized_alias)` rows with `approval_status = 'pending'` (`ON CONFLICT DO NOTHING` or explicit pre-check).
4. **Questions & Revisions (`questions`, `question_revisions`):**
   - Insert `questions` (`status = 'draft'`, `current_revision = NULL`).
   - Insert `question_revisions` (`revision = 1`, `approved_at = NULL`, `content_hash`).
5. **Answer Mappings (`question_answers`):** Insert `(question_id, question_revision, entity_id, evidence, approval_status = 'pending')`.
6. **Scoring (`rarity_scores`):** Insert `(mapping_id, score_version_id, tier_code, points, rationale, source_kind)` referencing a `draft` `score_versions` row.

### Duplicate Prevention, Recovery & Auditability
- **Pre-Flight Dry Run:** Validate all Pydantic models, check `content_hash` against existing `question_revisions`, and verify target `score_version_id` is `'draft'` before opening the write transaction.
- **Transactional Rollback:** Any constraint violation rolls back the entire batch atomically—leaving zero partial questions, orphaned revisions, or unlinked mappings.
- **Audit Trail:** Each import run writes an immutable local/CI manifest (`import_batch_id`, `started_at`, `committed_at`, `inserted_counts`, `skipped_duplicates`, `status`).

---

## 4. Content Approval & Daily Puzzle Publication

1. **Question & Answer Promotion:**
   - Inside an atomic transaction, set `question_revisions.approved_at = clock_timestamp()`, `questions.status = 'approved'`, `questions.current_revision = <rev>`, `question_answers.approval_status = 'approved'`, `question_answers.approved_at = clock_timestamp()`, and `accepted_aliases.approval_status = 'approved'`.
   - Migration `0002`'s deferred FK (`questions_current_revision_fkey`) validates at commit; Migration `0005` immediately locks the approved revision as immutable.
2. **Score Version Activation:**
   - Transition `score_versions.status` from `'draft'` to `'active'` (or `'frozen'` for daily puzzles) with `published_at = clock_timestamp()`.
3. **Daily Puzzle Publication:**
   - Create `daily_puzzles` (`status = 'draft'`, `mode = 'daily'`, pinned `score_version_id`, `rules_version`, `content_hash`).
   - Insert exactly 7 `puzzle_questions` (`position` `1..7`, distinct `question_id`s, pinned `question_revision`).
   - Update `daily_puzzles.status = 'published'`, `published_at = clock_timestamp()`.
   - Migration `0005`'s deferred constraint trigger (`daily_puzzles_require_seven_questions_trg`) verifies all 7 positions (`1..7`) and unique questions at `COMMIT`.
