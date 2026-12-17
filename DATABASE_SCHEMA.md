# Database Schema

## Conventions
PostgreSQL is authoritative. Use UUID keys, timestamptz server times, UTC date for daily puzzles, immutable content revisions, and foreign keys. Canonical answers and aliases are private. The schema below is a design only; no SQL migration is created.

## Tables

### players
- Columns: player_id uuid PK; auth_user_id uuid nullable unique; created_at timestamptz; status text (active, suspended, merged); privacy_version text.
- One player owns many sessions. Anonymous players have `auth_user_id IS NULL`.
- Index: `auth_user_id` unique where non-null; `status`.

### player_credentials
- Columns: credential_id uuid PK; player_id uuid FK players (`ON DELETE RESTRICT`); credential_hash text unique; status text (active, rotated, revoked); created_at timestamptz; last_used_at timestamptz nullable; expires_at timestamptz nullable; revoked_at timestamptz nullable.
- Never store plaintext credentials in this table or any log. `credential_hash` stores `HMAC-SHA256(server_pepper, raw_credential)` (or equivalent keyed/salted cryptographic digest of a 256-bit CSPRNG token).
- Index: `credential_hash` (unique), `(player_id, status)`.
- Supports anonymous credential validation, credential rotation (issuing a new row and revoking/expiring the previous row without changing `player_id`), and account linking (attaching `players.auth_user_id` and revoking obsolete anonymous credentials).

### questions
- Columns: question_id uuid PK; status text (draft, approved, retired); current_revision integer; created_at/updated_at timestamptz.
- Logical question identity. This ID is the key globally reserved once for unlimited mode.
- Index: status.

### question_revisions
- Columns: question_id uuid FK questions (`ON DELETE RESTRICT`); revision integer; prompt text; category text; difficulty smallint; semantic_fingerprint text nullable; locale text; content_hash text; created_at timestamptz; approved_at timestamptz nullable.
- PK `(question_id, revision)`. Once approved or referenced by `puzzle_questions`, `session_questions`, or `question_reservations`, revisions are immutable; edits create a new revision.
- Index `(locale, category, difficulty)`.

### entities
- Columns: entity_id uuid PK; entity_type text; canonical_label text; locale text; external_ids jsonb; status text; created_at timestamptz.
- Unique active canonical identity on `(locale, entity_type, canonical_label)`; index `entity_type/status` and optional GIN `external_ids`.
- Never delete or overwrite entities referenced by approved mappings or historical submissions (`ON DELETE RESTRICT`); retire instead.

### accepted_aliases
- Columns: alias_id uuid PK; entity_id uuid FK entities (`ON DELETE RESTRICT`); alias_text text; normalized_alias text; locale text; alias_type text; source_id uuid nullable FK data_sources; approval_status text (pending, approved, retired); approved_by uuid nullable; approved_at timestamptz nullable.
- Unique `(entity_id, locale, normalized_alias)`; lookup index `(locale, normalized_alias)`; index `entity_id` and `approval_status`.
- Only `approved` aliases are used by gameplay. Never delete aliases referenced for audit; transition `approval_status` to `retired`.

### question_answers
- Columns: mapping_id uuid PK; question_id uuid; question_revision integer; entity_id uuid FK entities (`ON DELETE RESTRICT`); evidence text; approval_status text (pending, approved, retired); approved_by uuid nullable; approved_at timestamptz nullable.
- FK `(question_id, question_revision)` to `question_revisions` (`ON DELETE RESTRICT`).
- Unique `(question_id, question_revision, entity_id)`; index `(question_id, question_revision, approval_status)` and `entity_id`.
- This mapping identifies correct entities for one specific prompt revision; rarity lives in `rarity_scores`. Never delete rows referenced by `rarity_scores` or `submissions` (`ON DELETE RESTRICT`).

### score_versions
- Columns: score_version_id uuid PK; mode text (unlimited, daily); version_number integer; status text (draft, active, frozen, retired); tier_config jsonb; created_at/published_at timestamptz.
- Unique `(mode, version_number)` and `UNIQUE (score_version_id, mode)`; index `(mode, status)`.
- Once `status` becomes `active` or `frozen` (required before any `daily_puzzles` or `game_sessions` reference), `mode`, `tier_config`, and associated `rarity_scores` are immutable.

### rarity_scores
- Columns: rarity_score_id uuid PK; mapping_id uuid FK question_answers (`ON DELETE RESTRICT`); score_version_id uuid FK score_versions (`ON DELETE RESTRICT`); tier_code text; points integer; rationale text; source_kind text (editorial, crowd_snapshot); created_at timestamptz.
- Unique `(mapping_id, score_version_id)`; check `points >= 0`; index `(score_version_id, mapping_id)`.
- Immutable once the parent `score_version_id` is `active` or `frozen`.

### daily_puzzles
- Columns: daily_puzzle_id uuid PK; puzzle_date date unique; mode text NOT NULL DEFAULT 'daily'; status text (draft, scheduled, published, retired); score_version_id uuid; rules_version text; published_at timestamptz nullable; content_hash text.
- Check `mode = 'daily'`.
- Composite FK `(score_version_id, mode)` to `score_versions (score_version_id, mode)` (`ON DELETE RESTRICT`), guaranteeing daily puzzles only pin `'daily'` score versions.
- Unique `(daily_puzzle_id, score_version_id)`.
- Index `(status, puzzle_date)`. Published rows are immutable and reproducible.

### puzzle_questions
- Columns: daily_puzzle_id uuid FK daily_puzzles (`ON DELETE RESTRICT`); position smallint; question_id uuid; question_revision integer.
- PK `(daily_puzzle_id, position)`; unique `(daily_puzzle_id, question_id)`; unique `(daily_puzzle_id, position, question_id, question_revision)`; FK `(question_id, question_revision)` to `question_revisions` (`ON DELETE RESTRICT`).
- Check `position` between 1 and 7. Publication requires seven distinct approved revisions and freezes the row set.

### game_sessions
- Columns: session_id uuid PK; player_id uuid FK players (`ON DELETE RESTRICT`); mode text (unlimited, daily); daily_puzzle_id uuid nullable; score_version_id uuid; status text (active, completed, abandoned); started_at timestamptz; completed_at timestamptz nullable; total_score integer default 0.
- Check `(mode = 'daily' AND daily_puzzle_id IS NOT NULL) OR (mode = 'unlimited' AND daily_puzzle_id IS NULL)`.
- Check `total_score >= 0` and `(status = 'completed') = (completed_at IS NOT NULL)`.
- Unique `(session_id, mode)` and unique `(session_id, daily_puzzle_id)`.
- FK `(score_version_id, mode)` to `score_versions (score_version_id, mode)` (`ON DELETE RESTRICT`).
- Composite FK `(daily_puzzle_id, score_version_id)` to `daily_puzzles (daily_puzzle_id, score_version_id)` (`ON DELETE RESTRICT`, PostgreSQL `MATCH SIMPLE`: skipped when `daily_puzzle_id IS NULL` for unlimited mode; strictly enforces `game_sessions.score_version_id = daily_puzzles.score_version_id` for daily mode).
- Index `(player_id, started_at desc)`, `(status, started_at)`, `daily_puzzle_id`.
- Note: Per-session token hashes are removed; ownership is verified via the caller's authenticated `player_id` (from `player_credentials` or account JWT).

### question_reservations
- Columns: question_id uuid PK FK questions (`ON DELETE RESTRICT`); session_id uuid; mode text NOT NULL DEFAULT 'unlimited'; question_revision integer; reserved_at timestamptz; reservation_status text (reserved, consumed, abandoned); reason text nullable.
- Check `mode = 'unlimited'`.
- Composite FK `(session_id, mode)` to `game_sessions (session_id, mode)` (`ON DELETE RESTRICT`), guaranteeing at the database level that reservations can belong ONLY to unlimited sessions.
- FK `(question_id, question_revision)` to `question_revisions` (`ON DELETE RESTRICT`).
- Unique `(session_id, question_id, question_revision)`.
- PK `question_id` is the permanent uniqueness guard for unlimited allocation. Never delete or reassign. Daily mode creates no rows.
- Index `session_id`, `reserved_at`, `reservation_status`. Status is audit data; abandoned reservations remain unavailable.

### session_questions
- Columns: session_question_id uuid PK; session_id uuid; mode text NOT NULL; daily_puzzle_id uuid nullable; position smallint; question_id uuid; question_revision integer; started_at timestamptz nullable; deadline_at timestamptz nullable; resolved_at timestamptz nullable; state text (pending, active, correct, timed_out); score_awarded integer default 0; winning_submission_id uuid nullable unique.
- Unique `(session_id, position)` and `(session_id, question_id)`.
- Partial unique index `UNIQUE (session_id) WHERE state = 'active'` (at most one active question per session).
- Check `position` 1..7, `score_awarded >= 0`.
- Check `(mode = 'daily' AND daily_puzzle_id IS NOT NULL) OR (mode = 'unlimited' AND daily_puzzle_id IS NULL)`.
- Timer & state invariant checks:
  - `(state = 'pending' AND started_at IS NULL AND deadline_at IS NULL AND resolved_at IS NULL AND score_awarded = 0 AND winning_submission_id IS NULL)`
  - `OR (state = 'active' AND started_at IS NOT NULL AND deadline_at IS NOT NULL AND deadline_at > started_at AND resolved_at IS NULL AND winning_submission_id IS NULL)`
  - `OR (state = 'correct' AND started_at IS NOT NULL AND deadline_at IS NOT NULL AND deadline_at > started_at AND resolved_at IS NOT NULL AND winning_submission_id IS NOT NULL)`
  - `OR (state = 'timed_out' AND started_at IS NOT NULL AND deadline_at IS NOT NULL AND deadline_at > started_at AND resolved_at IS NOT NULL AND score_awarded = 0 AND winning_submission_id IS NULL)`.
- Foreign keys:
  - `FK (session_id, mode)` to `game_sessions (session_id, mode)` (`ON DELETE RESTRICT`).
  - `FK (session_id, daily_puzzle_id)` to `game_sessions (session_id, daily_puzzle_id)` (`MATCH SIMPLE`, enforced when `daily_puzzle_id IS NOT NULL`, ensuring daily session questions reference the session's `daily_puzzle_id`).
  - `FK (daily_puzzle_id, position, question_id, question_revision)` to `puzzle_questions (daily_puzzle_id, position, question_id, question_revision)` (`MATCH SIMPLE`, enforced when `daily_puzzle_id IS NOT NULL`, guaranteeing daily session questions match the published puzzle's question, position, and revision).
  - `FK (question_id, question_revision)` to `question_revisions` (`ON DELETE RESTRICT`).
  - Composite `FK (session_question_id, winning_submission_id, state)` to `submissions (session_question_id, submission_id, outcome)` (`DEFERRABLE INITIALLY DEFERRED`, `MATCH SIMPLE`: skipped when `winning_submission_id IS NULL`; when non-null, `state` must be `'correct'`, unambiguously binding `winning_submission_id` to a `'correct'` submission on the exact same `session_question_id`).
- Index `(session_id, state, position)` and partial index `(deadline_at) WHERE state = 'active'` for background timeout sweeping.
- Unlimited rows additionally maintain a transactional invariant verifying 1-to-1 alignment with `question_reservations (session_id, question_id, question_revision)`.

### submissions
- Columns: submission_id uuid PK; session_question_id uuid FK session_questions (`ON DELETE RESTRICT`); idempotency_key uuid; request_hash text; raw_answer text; normalized_answer text; outcome text (incorrect, correct, late); matched_mapping_id uuid nullable FK question_answers (`ON DELETE RESTRICT`); points_awarded integer default 0; received_at timestamptz; response_snapshot jsonb.
- Unique `(session_question_id, idempotency_key)`.
- Unique `(session_question_id, submission_id, outcome)` (target of the composite winning-submission FK on `session_questions`).
- Partial unique index `UNIQUE (session_question_id) WHERE outcome = 'correct'` (hard database guard against double correct awards).
- Check `points_awarded >= 0` and `(outcome = 'correct') = (matched_mapping_id IS NOT NULL)`.
- Index `(session_question_id, received_at)`, `matched_mapping_id`, `(outcome, received_at)`.
- Snapshot only the public API response needed for exact retry replay; never store answer keys, aliases, or player credentials in `response_snapshot`.

### idempotency_records
- Columns: idempotency_record_id uuid PK; player_id uuid NOT NULL FK players (`ON DELETE RESTRICT`); operation text NOT NULL (`unlimited_session_create`, `daily_session_create`, `session_advance`); idempotency_key uuid NOT NULL; request_hash text NOT NULL; status text NOT NULL (`in_progress`, `completed`, `expired`); response_status integer nullable; response_snapshot jsonb nullable; resource_id uuid nullable; created_at timestamptz NOT NULL; expires_at timestamptz NOT NULL.
- Check `(status = 'in_progress' AND response_status IS NULL AND response_snapshot IS NULL) OR (status = 'completed' AND response_status IS NOT NULL AND response_snapshot IS NOT NULL) OR (status = 'expired' AND response_status IS NULL AND response_snapshot IS NULL)`.
- Check `expires_at > created_at`.
- Unique `(player_id, operation, idempotency_key)`.
- Partial index `(expires_at) WHERE status = 'completed'` (for periodic snapshot pruning of expired records) and `(player_id, resource_id)`.
- Supports persistent idempotency for unlimited session creation (`POST /api/v1/sessions`), daily session creation (`POST /api/v1/daily/sessions`), and advance operations (`POST /api/v1/sessions/{session_id}/advance`). Individual answer submissions continue using `submissions (session_question_id, idempotency_key)`.
- **Atomic claim mechanism (single transaction):** Relying solely on a unique constraint at the end of a transaction allows concurrent duplicate requests to execute side effects before failing. Instead, every guarded operation MUST claim its key *first* inside the transaction:
  1. Execute `INSERT INTO idempotency_records (..., status, created_at, expires_at) VALUES (..., 'in_progress', clock_timestamp(), ...) ON CONFLICT (player_id, operation, idempotency_key) DO NOTHING RETURNING idempotency_record_id`.
  2. **Claim succeeded:** Only the transaction that inserted the `in_progress` row is allowed to execute the operation. It executes the operation, updates the same `idempotency_records` row to `status = 'completed'`, `response_status`, `response_snapshot`, and `resource_id`, and commits in one atomic transaction. If the operation fails (e.g., `409 QUESTION_POOL_EXHAUSTED` or `409 SESSION_NOT_READY`), the entire transaction—including the `in_progress` claim—rolls back.
  3. **Conflict (another transaction already holds the key):** Execute `SELECT ... FROM idempotency_records WHERE player_id = $1 AND operation = $2 AND idempotency_key = $3 FOR UPDATE`. If the claiming transaction is still `in_progress` and uncommitted, PostgreSQL blocks the second transaction on the uncommitted row lock until the claimer commits or rolls back. If the claimer rolled back, the waiter sees no row and may re-attempt the atomic claim (or return `503` on transient failure). Once the claimer commits (`status = 'completed'` or `'expired'`):
     - If `request_hash` differs: return `409 IDEMPOTENCY_KEY_REUSED` without mutating state (enforced both while `completed` and after tombstone pruning to `expired`).
     - If `status = 'expired'` OR `clock_timestamp() >= expires_at`: return `409 IDEMPOTENCY_KEY_EXPIRED` without replaying or re-executing.
     - Otherwise (`status = 'completed'`, `clock_timestamp() < expires_at`, and `request_hash` matches): replay `response_status` and `response_snapshot` without executing the operation.
- **Permanent lightweight tombstones and snapshot pruning:**
  - *Configurable retention:* `expires_at = created_at + IDEMPOTENCY_TTL` (configurable retention period, default 24 hours).
  - *No row deletion:* `idempotency_records` rows are **never** deleted after `IDEMPOTENCY_TTL`. Instead, expired records become permanent lightweight tombstones retaining `(player_id, operation, idempotency_key)`, `request_hash`, `resource_id`, `created_at`, `expires_at`, and `status = 'expired'`, while the larger `response_snapshot` and `response_status` are pruned (`NULL`). Because the unique key tuple remains permanently, an old retry can **never** silently be treated as a new request and trigger duplicate session creation or unintended session advancement.
  - *Behavior after snapshot pruning:* Once `response_snapshot` is removed (`status = 'expired'`), any retry with the same `(player_id, operation, idempotency_key)` still hits the tombstone: a mismatched `request_hash` returns `409 IDEMPOTENCY_KEY_REUSED`, and a matching `request_hash` returns `409 IDEMPOTENCY_KEY_EXPIRED` (never re-executing). Clients must generate a new `Idempotency-Key` UUID for any genuinely new operation.
  - *Concurrent-safe pruning:* Periodic cleanup updates only expired `completed` rows using `UPDATE idempotency_records SET status = 'expired', response_status = NULL, response_snapshot = NULL WHERE idempotency_record_id IN (SELECT idempotency_record_id FROM idempotency_records WHERE status = 'completed' AND expires_at <= clock_timestamp() ORDER BY expires_at ASC LIMIT <batch_size> FOR UPDATE SKIP LOCKED)`. Filtering `status = 'completed'` and using `FOR UPDATE SKIP LOCKED` ensures cleanup never touches `in_progress` claims and never blocks or modifies a record currently locked (`FOR UPDATE`) by an active request.
- Never store plaintext credentials or answer keys in `response_snapshot`.

### data_sources
- Columns: source_id uuid PK; name text; source_url text; dataset_version text; license_id text; attribution text; retrieved_at timestamptz; checksum text nullable; notes text.
- Index `(name, dataset_version)`, `license_id`. Imported entities and aliases reference the source/version.

## Relationships
- A player may own multiple `player_credentials` (for anonymous access and rotation), `idempotency_records` (for launches and advances), and many `game_sessions`.
- A question has immutable revisions. Revisions map to accepted entities through `question_answers`.
- An entity has aliases; a question-answer mapping has a score row per score version.
- A daily puzzle has seven ordered `puzzle_questions`; many player sessions may reference it, each pinning the puzzle's `score_version_id`.
- A session has seven ordered `session_questions` (position 1 starts `active`; positions 2–7 start `pending` with NULL `started_at`/`deadline_at`) and many submission attempts per position.
- An unlimited session has seven `question_reservations` (`mode = 'unlimited'`). A daily session has none.
- Imported data is traceable to `data_sources`.

## Immutability guarantees
- **Question revisions:** Approved or referenced `question_revisions` rows are append-only. Edits insert a higher `revision` and update `questions.current_revision`; `ON DELETE RESTRICT` blocks deletion.
- **Answer mappings and aliases:** `entities`, `accepted_aliases`, and `question_answers` rows referenced by `rarity_scores`, `submissions`, or approved/published content cannot be deleted or mutated in place; retiring an alias or mapping transitions `approval_status = 'retired'` while preserving historical `matched_mapping_id` references.
- **Scoring revisions:** Once `score_versions.status` is `active` or `frozen`, `tier_config` and all child `rarity_scores` rows are immutable (`UPDATE`/`DELETE` blocked by service rules and database guard triggers/RLS). Re-scoring requires creating a new `score_versions` row.
- **Daily puzzles:** Published `daily_puzzles` and their seven `puzzle_questions` are immutable (`status = 'published'`).

## Atomic unlimited allocation and performance
In one transaction, first execute the atomic `idempotency_records` claim for `(player_id, 'unlimited_session_create', idempotency_key)` (waiting/replaying or returning `409 IDEMPOTENCY_KEY_REUSED` / `409 IDEMPOTENCY_KEY_EXPIRED` if already claimed). The claiming transaction then takes a transaction-scoped advisory lock (`pg_advisory_xact_lock`) dedicated to the unlimited allocator. Select seven distinct approved logical question IDs with current approved revisions and approved answer mappings, excluding every `question_reservations` row. Lock candidate rows, create the `game_sessions` row (pinning the active `unlimited` `score_version_id`), insert the seven permanent `question_reservations`, insert the seven `session_questions` using a single sampled `clock_timestamp()` (via a `WITH ts AS (SELECT clock_timestamp() AS now_ts)` CTE, PL/pgSQL variable, or equivalent) so position 1 is `active` with `started_at = now_ts` and `deadline_at = now_ts + interval '30 seconds'` while positions 2–7 are `pending` with NULL timestamps, update `idempotency_records` to `status = 'completed'` with the response snapshot, and commit only if all seven are present. If fewer than seven are eligible, roll back everything (including the `in_progress` `idempotency_records` claim) and return `QUESTION_POOL_EXHAUSTED` with required and available counts. The `question_reservations.question_id` PK is the final concurrency guard.

- **Why it is safe:** Acquiring `pg_advisory_xact_lock` *before* counting/selecting eligible candidates prevents concurrent allocators from locking overlapping rows, encountering partial shortfalls, or falsely returning `QUESTION_POOL_EXHAUSTED`. Because the lock is transaction-scoped, PostgreSQL releases it automatically on commit, rollback, or connection drop.
- **Serialization trade-off:** Concurrent unlimited launches (`POST /api/v1/sessions`) serialize on the allocation lock. Daily session creation (`POST /api/v1/daily/sessions`), submissions, advances, reads, and history do **not** take this lock and run unblocked. Keeping the transaction strictly limited to SQL reads/inserts (no external I/O) keeps lock duration in the single-digit millisecond range.
- **Concurrent launch testing:** Integration tests against real PostgreSQL will execute `N` parallel `POST /api/v1/sessions` launches across four scenarios: (1) pool `>= 7 * N` (all `N` succeed with pairwise disjoint questions); (2) pool `< 7 * N` (exact `floor(available / 7)` succeed, remainder fail cleanly with `409 QUESTION_POOL_EXHAUSTED` and zero partial sessions/reservations); (3) mixed concurrent unlimited launches, daily launches, and answer submissions; and (4) mid-transaction failures verifying clean lock release.
- **When to reconsider:** Keep this strategy for initial launch; only consider an alternative (e.g., `FOR UPDATE SKIP LOCKED` over randomized candidate batches with shortfall retry) if production metrics show unlimited-launch lock wait p95/p99 or timeouts exceeding SLOs under high concurrent launch RPS.

## Daily publication and session creation
A publisher transaction creates one UTC-date `daily_puzzles` row (`mode = 'daily'`), selects and pins seven distinct approved revisions plus a frozen `'daily'` `score_version_id`, inserts `puzzle_questions`, verifies exactly seven, computes the content hash, then publishes.

Player daily session creation (`POST /api/v1/daily/sessions`) uses a separate non-reserving transaction: it verifies the player identity, executes the atomic `idempotency_records` claim for `(player_id, 'daily_session_create', idempotency_key)`, reads the `published` `daily_puzzles` row for the target UTC date (`404 DAILY_CHALLENGE_UNAVAILABLE` if missing), creates a `game_sessions` row (`mode = 'daily'`, referencing `daily_puzzle_id` and pinning `daily_puzzles.score_version_id`), copies the seven `puzzle_questions` into `session_questions` using a single sampled `clock_timestamp()` (`now_ts`) so position 1 is `active` with `started_at = now_ts` and `deadline_at = now_ts + interval '30 seconds'` while positions 2–7 are `pending` with NULL deadlines, atomically updates `idempotency_records` to `status = 'completed'`, and touches zero `question_reservations`. Unlimited and daily questions may overlap because their allocation rules are separate.

## Timer activation, `clock_timestamp()` correctness, and expiration sweepers
- **Why `clock_timestamp()` is required instead of `now()`:** In PostgreSQL, `now()` returns `transaction_timestamp()`, which is frozen at the moment the transaction begins. If a transaction starts before a deadline, blocks waiting on a row lock or advisory lock, and acquires the lock after the deadline has passed, `now()` would still report the stale pre-wait timestamp—falsely accepting a late submission or starting a question timer with a backdated `started_at`. All deadline comparisons, question activations (`started_at`, `deadline_at`), submission receipts (`received_at`), timeout resolutions (`resolved_at`), and auto-completions (`completed_at`) MUST use `clock_timestamp()` *after* lock acquisition.
- **Single-sampled activation timestamp:** Whenever activating a question (unlimited launch, daily launch, or `/advance`), sample `clock_timestamp()` **once** via a CTE (`WITH ts AS (SELECT clock_timestamp() AS now_ts)`), PL/pgSQL variable, or equivalent SQL construct and compute both `started_at = now_ts` and `deadline_at = now_ts + interval '30 seconds'` from that exact sample so there is zero microsecond drift between the two columns.
- Position 1 starts `active` (`started_at = now_ts`, `deadline_at = now_ts + interval '30 seconds'`) at session creation. Positions 2–7 start `pending` (`started_at = NULL`, `deadline_at = NULL`).
- Advancing from position `k` (`1..6`) to `k + 1` atomically claims `(player_id, 'session_advance', idempotency_key)` in `idempotency_records`, locks `game_sessions` then `session_questions` in ascending `position` order, verifies position `k` is terminal (or resolves it as `timed_out` with `resolved_at = clock_timestamp()` if `clock_timestamp() >= deadline_at`), samples `clock_timestamp()` once (`now_ts`) to transition position `k + 1` from `pending` to `active` with `started_at = now_ts` and `deadline_at = now_ts + interval '30 seconds'`, and updates `idempotency_records` to `status = 'completed'` in the same transaction.
- Reloads (`GET /current`), retries, and repeated `GET` requests never modify `started_at` or `deadline_at`.
- **Silent expiration and deterministic sweeper locking:**
  - *Lazy resolution:* Any endpoint touching an `active` row with `clock_timestamp() >= deadline_at` after acquiring locks transitions it to `timed_out` (`score_awarded = 0`, `resolved_at = clock_timestamp()`) and auto-completes the session (`completed_at = clock_timestamp()`) if it is position 7.
  - *Background timeout sweeper locking strategy:*
    1. **Candidate selection:** Query expired candidates (`SELECT DISTINCT session_id FROM session_questions WHERE state = 'active' AND deadline_at <= clock_timestamp() ORDER BY session_id ASC LIMIT <batch_size>`).
    2. **Deterministic lock hierarchy:** Always lock `game_sessions` **before** `session_questions`. For the candidate batch in **ascending `session_id` order**, execute `SELECT ... FROM game_sessions WHERE session_id = ANY($1) ORDER BY session_id ASC FOR UPDATE OF game_sessions SKIP LOCKED`. Then, for each locked session, lock its `session_questions` rows in **ascending `position` order** (`FOR UPDATE`).
    3. **Post-lock recheck:** After obtaining both locks, recheck `game_sessions.status = 'active'`, `session_questions.state = 'active'`, and `deadline_at <= clock_timestamp()` before transitioning the expired question to `timed_out` (`score_awarded = 0`, `resolved_at = clock_timestamp()`). When position 7 times out, set `game_sessions.status = 'completed'`, `completed_at = clock_timestamp()`, and finalize `total_score`.
    4. **Why `SKIP LOCKED` + ordering avoids deadlocks and duplicates:** Ascending `session_id` -> ascending `position` matches the exact lock hierarchy used by player endpoints, preventing lock-order inversion deadlocks. Using `SKIP LOCKED` on `game_sessions` ensures the sweeper never blocks live player requests and never collides with another concurrent sweeper worker; any skipped session is picked up on the next sweep cycle, and post-lock state/deadline rechecking guarantees at most one timeout resolution per question.
  - *Background abandonment sweeper:* Uses the same deterministic lock order (`game_sessions` in ascending `session_id` order with `FOR UPDATE SKIP LOCKED`, then `session_questions` in ascending `position` order, then `question_reservations` if unlimited), rechecks inactivity after locking, and marks long-inactive sessions `game_sessions.status = 'abandoned'` (and unlimited `question_reservations.reservation_status = 'abandoned'`) without starting `pending` timers or releasing reservations.

## Submission concurrency, idempotency, and score integrity
Every state-changing session/question transaction acquires row locks in one deterministic order to prevent deadlocks: **`game_sessions` (`FOR UPDATE`) first, then `session_questions` in ascending `position` order (`FOR UPDATE`)**. Time comparisons always use PostgreSQL `clock_timestamp()` after lock acquisition.

Within `POST /api/v1/sessions/{session_id}/questions/{position}/submissions`:
1. **Repeated identical requests (same `idempotency_key`, same `request_hash`):** Checked *first* under lock via `submissions (session_question_id, idempotency_key)`. Returns the stored `response_snapshot` with HTTP `200` without re-checking deadlines, re-scoring, or mutating state. If two identical requests race before the first commits, the second blocks on the row lock and then reads the committed row.
2. **Idempotency key reuse with different payload (same `idempotency_key`, different `request_hash`):** Returns `409 IDEMPOTENCY_KEY_REUSED` without mutating state or score. Idempotency keys are scoped per individual request (`(session_question_id, idempotency_key)`), so legitimate retries after an incorrect answer use a fresh `Idempotency-Key` and are never blocked.
3. **Two simultaneous correct submissions (distinct keys `K1`, `K2`):** The first transaction holding the locks sees `state = 'active'` and `clock_timestamp() < deadline_at`, inserts `submissions (outcome = 'correct', points_awarded = P, received_at = clock_timestamp())`, updates `session_questions` (`state = 'correct'`, `score_awarded = P`, `winning_submission_id = submission_id`, `resolved_at = clock_timestamp()`), increments `game_sessions.total_score` (and auto-completes with `completed_at = clock_timestamp()` if `position = 7`), and commits. The second transaction then acquires the locks, sees `state = 'correct'`, and aborts/returns `409 QUESTION_ALREADY_RESOLVED` without awarding points. The partial unique index `WHERE outcome = 'correct'` and composite `winning_submission_id` FK guarantee at most one winner even if application checks were bypassed.
4. **Two simultaneous incorrect submissions (distinct keys `K1`, `K2`):** Both serialize on the row locks. If `clock_timestamp() < deadline_at` for both, each inserts its own `submissions` row (`outcome = 'incorrect'`, `points_awarded = 0`, `received_at = clock_timestamp()`), leaves `session_questions.state = 'active'` with unchanged `started_at`/`deadline_at`, and returns `outcome: "incorrect"`, `retry_allowed: true`.
5. **Correct submission arriving alongside a timeout:** Deadline check (`clock_timestamp() >= deadline_at`) executes *before* answer scoring under the row locks.
   - If the submission acquires the lock with `clock_timestamp() < deadline_at`, it commits `outcome = 'correct'` and awards points; any subsequent sweeper/read sees `state = 'correct'` and skips timeout.
   - If the submission acquires the lock with `clock_timestamp() >= deadline_at`, or if the background sweeper already transitioned `state` to `'timed_out'` for the current position (before advancing), the question resolves/remains `timed_out` (`score_awarded = 0`, `resolved_at = coalesce(resolved_at, clock_timestamp())`), the submission is recorded as `outcome = 'late'`, `points_awarded = 0`, `received_at = clock_timestamp()` (auto-completing if `position = 7`), and returns `outcome: "late"`, `retry_allowed: false` (never awarding points). Once the session advances past that position or completes, further submissions to old positions return `409 WRONG_QUESTION_POSITION` or `409 SESSION_NOT_ACTIVE`.

Never accept score, tier, match IDs, completion flags, or timestamps as authoritative request values.

## Unresolved schema choices
Account requirement for future modes and cross-device anonymous identity (beyond optional account linking via `auth_user_id`); whether one player is limited to one session per UTC `daily_puzzle_id`; raw incorrect-answer retention window; abandonment inactivity retention TTL (`SESSION_ABANDON_AFTER`); policy for content correction after publication; whether daily questions may overlap unlimited reserved questions (this design allows overlap); and whether exhaustion is retriable after new content is approved.

