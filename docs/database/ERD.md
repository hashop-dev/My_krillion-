# Rocket Database Entity Relationship Diagram (ERD)

This directory documents the **actual implemented PostgreSQL schema** of Rocket across all 17 application tables created by Milestone 2 migrations [`0001`](../../supabase/migrations/0001_extensions_and_players.sql) through [`0005`](../../supabase/migrations/0005_immutability_triggers_and_rls.sql).

## Diagrams

| View | Editable Source | Scalable Vector | High-Res Image | Scope |
|---|---|---|---|---|
| **Complete Overview (All 17 Tables)** | [rocket_database_erd.mmd](rocket_database_erd.mmd) | [rocket_database_erd.svg](rocket_database_erd.svg) | [rocket_database_erd.png](rocket_database_erd.png) | All 17 tables, 140 columns, all FKs, composite FKs, and circular relationships |
| **Content, Scoring & Daily Challenges** | [rocket_content_scoring_erd.mmd](rocket_content_scoring_erd.mmd) | [rocket_content_scoring_erd.svg](rocket_content_scoring_erd.svg) | [rocket_content_scoring_erd.png](rocket_content_scoring_erd.png) | Groups 2, 3, and 4 in high-legibility detail |
| **Gameplay, Identity & Sessions** | [rocket_gameplay_sessions_erd.mmd](rocket_gameplay_sessions_erd.mmd) | [rocket_gameplay_sessions_erd.svg](rocket_gameplay_sessions_erd.svg) | [rocket_gameplay_sessions_erd.png](rocket_gameplay_sessions_erd.png) | Groups 1 and 5 plus boundary references |

---

## Five Logical Database Groups

| Group | Tables | Visual Style | Purpose |
|---|---|---|---|
| **1. Player & Identity** | `players`, `player_credentials` | Blue (`#eff6ff` / `#3b82f6`) | Pseudonymous player IDs, optional `auth_user_id` linking, and `HMAC-SHA256` hashed anonymous credentials |
| **2. Content & Provenance** | `data_sources`, `questions`, `question_revisions`, `entities`, `accepted_aliases` | Emerald (`#ecfdf5` / `#10b981`) | Source attribution, immutable prompt revisions, canonical entities, and normalized aliases |
| **3. Answers & Scoring** | `question_answers`, `score_versions`, `rarity_scores` | Amber (`#fffbeb` / `#d97706`) | Revision-pinned answer mappings, mode-scoped score versions, and immutable point bands |
| **4. Daily Challenges** | `daily_puzzles`, `puzzle_questions` | Violet (`#f5f3ff` / `#7c3aed`) | UTC-date daily puzzles pinned to `'daily'` score versions and 7 ordered approved revisions |
| **5. Gameplay & Sessions** | `game_sessions`, `question_reservations`, `session_questions`, `submissions`, `idempotency_records` | Rose (`#fff1f2` / `#e11d48`) | Mode-isolated sessions, permanent global unlimited reservations, 30s per-question state/timers, submissions, and persistent idempotency tombstones |

---

## Relationship & Notation Conventions

- **Column keys:** `PK` = Primary Key, `FK` = Foreign Key, `UK` = Unique Constraint / Index member. Multiple flags (e.g., `PK,FK,UK`) indicate a column participates in more than one constraint.
- **Cardinality (Mermaid crow's foot):**
  - `||--o{` : Mandatory one parent to zero or more children (`NOT NULL` FK).
  - `|o--o{` : Optional zero-or-one parent to zero or more children (nullable FK or `MATCH SIMPLE` nullable composite FK).
  - `||--o|` : Mandatory one parent to zero-or-one child (unique FK on child, e.g. `questions` → `question_reservations`).
  - `|o--o|` : Conditional one-to-one / deferred circular FK.
  - `|o..o|` : Dashed line representing trigger-enforced 1-to-1 invariant (`question_reservations` ↔ `session_questions` for `mode = 'unlimited'`).
- **PostgreSQL types:** Exact implemented types (`uuid`, `text`, `int2` / `smallint`, `int4` / `integer`, `date`, `timestamptz`, `jsonb`) alongside `NOT NULL` / `NULL` nullability and key `DEFAULT` / `CHECK` clauses.

---

## Constraints Beyond Native Crow's-Foot Notation

Mermaid `erDiagram` lines show entity-to-entity connections, while PostgreSQL enforces additional structural guarantees that cannot be drawn directly in standard single-column crow's-foot lines:

1. **Composite Foreign Keys & `MATCH SIMPLE` Mode Isolation:**
   - `daily_puzzles (score_version_id, mode)` → `score_versions (score_version_id, mode)` (enforces `mode = 'daily'`).
   - `game_sessions (score_version_id, mode)` → `score_versions (score_version_id, mode)`.
   - `game_sessions (daily_puzzle_id, score_version_id)` → `daily_puzzles (daily_puzzle_id, score_version_id)` (`MATCH SIMPLE`: enforced whenever `daily_puzzle_id IS NOT NULL` in `'daily'` mode; skipped when `NULL` in `'unlimited'` mode).
   - `question_reservations (session_id, mode)` → `game_sessions (session_id, mode)` (enforces `mode = 'unlimited'`).
   - `session_questions (session_id, mode)` → `game_sessions (session_id, mode)`.
   - `session_questions (session_id, daily_puzzle_id)` → `game_sessions (session_id, daily_puzzle_id)` (`MATCH SIMPLE`).
   - `session_questions (daily_puzzle_id, position, question_id, question_revision)` → `puzzle_questions (daily_puzzle_id, position, question_id, question_revision)` (`MATCH SIMPLE`).
   - `question_answers`, `puzzle_questions`, `question_reservations`, and `session_questions` all reference `question_revisions (question_id, revision)` via composite FKs. *(Note: `question_answers` links to `questions` transitively through `question_revisions`, not via a direct FK to `questions`.)*

2. **Deferred Circular Foreign Keys (`DEFERRABLE INITIALLY DEFERRED`):**
   - `questions (question_id, current_revision)` → `question_revisions (question_id, revision)` (`NULL` allowed only when `questions.status = 'draft'`).
   - `session_questions (session_question_id, winning_submission_id, state)` → `submissions (session_question_id, submission_id, outcome)` (`MATCH SIMPLE`: skipped when `winning_submission_id IS NULL`; when set, binds `state = 'correct'` to a `'correct'` submission of the exact same `session_question_id`).

3. **Deferred Constraint Triggers:**
   - **Bidirectional unlimited reservation alignment:** `session_questions` (`WHEN mode = 'unlimited'`) ↔ `question_reservations` must match 1-to-1 on `(session_id, mode, question_id, question_revision)` at transaction commit. Daily sessions bypass `question_reservations`.
   - **Daily puzzle publication gate:** `daily_puzzles` transitioning to `status = 'published'` must have exactly 7 `puzzle_questions` rows at distinct positions `1..7` referencing 7 distinct `approved` questions and `approved_at IS NOT NULL` revisions.

4. **Partial Unique Indexes:**
   - `players (auth_user_id) WHERE auth_user_id IS NOT NULL`
   - `entities (locale, entity_type, canonical_label) WHERE status = 'active'`
   - `session_questions (session_id) WHERE state = 'active'` (at most one active timer per session)
   - `submissions (session_question_id) WHERE outcome = 'correct'` (at most one winning submission per question)

5. **Immutability, Tombstones & Security (`0005`):**
   - `BEFORE DELETE` and `BEFORE UPDATE` triggers prevent deletion or retroactive mutation of approved `question_revisions`, active/frozen `score_versions` and `rarity_scores`, `published` `daily_puzzles`/`puzzle_questions`, `question_reservations`, `session_questions` identity/active timers, and `idempotency_records` tombstones.
   - Row Level Security (RLS) is enabled on all 17 tables with zero privileges for `anon` and `authenticated`; runtime access is scoped to the dedicated `rocket_api` (`NOLOGIN`, `NOBYPASSRLS`) role.
