# System Architecture

## Scope and evidence

This is Rocket's approved design direction, not a recovered Krillion architecture. Phase 0 observed a seven-prompt, 25-second interface and first-party daily/submit routes. Rocket's seven-question modes, 30-second timer, and allocation rules are approved product decisions. Recommendations are labeled below.

## Components and responsibilities

### React, Vite, Tailwind
Render mode selection, prompts, countdown, feedback, progress, history, and completion. Initialize and persist an anonymous `player_credential` via `POST /api/v1/players/anonymous` (if not signed into an account) before launching a session. Submit free text with per-request `Idempotency-Key` headers and display API results. Never ship answer keys, accepted aliases, authoritative score logic, database credentials, or service-role keys. Use Framer Motion for transitions. Defer Three.js/React Three Fiber until the core loop works and a prototype justifies it.

### Node.js and Express
Expose REST APIs; initialize and validate anonymous player credentials (`HMAC-SHA256` hash lookup) or account JWTs; create daily and unlimited sessions via separate services; enforce server timers, retries, correctness, scoring, and automatic completion on question 7; run periodic timeout/abandonment sweepers; and return idempotent results. Keep these rules in server services and transaction-bound database operations.

### Supabase PostgreSQL
Persist immutable question revisions, approved answer mappings, published daily sets, score versions, player credentials (hashed only), sessions, reservations, attempts, and history. Enforce foreign keys (including composite mode, puzzle, score-version, and winning-submission invariants), unique constraints, deterministic row locks, and one-time score awards. Use RLS as defense in depth; privileged allocation/scoring runs through a trusted backend role or narrowly scoped database function.

### Python ingestion pipeline
Import licensed reference data, retain source/version/license/attribution metadata, deduplicate entities, and propose aliases or prompt candidates for human approval. It writes drafts and references, never mutates published snapshots or automatically promotes model suggestions to accepted answers.

## Service boundaries

Initially use one Express deployment with explicit modules:
- Identity service: anonymous player initialization (`POST /api/v1/players/anonymous`), credential hash validation, rotation, and account linking.
- Session service: state machine (`pending -> active -> correct|timed_out`), lazy and scheduled timeout resolution, ownership, advance, and automatic completion on question 7.
- Allocation service: advisory-locked permanent unlimited reservations (`POST /api/v1/sessions`); separate non-reserving daily session creation (`POST /api/v1/daily/sessions`) and read-only daily lookup (`GET /api/v1/daily`).
- Validation service: normalization, exact canonical and approved-alias matching.
- Scoring service: points from a pinned version; one award per question.
- History service: owner-authorized summaries.
- Ingestion worker: controlled draft/reference imports.

Avoid premature microservices. Keep unlimited allocation and daily-session creation in separate transaction functions because their allocation and reservation invariants differ.

## Data flow

### Anonymous player initialization
Before launching any session, an unauthenticated client calls `POST /api/v1/players/anonymous`. The server generates a UUIDv4 `player_id` and a 256-bit CSPRNG `player_credential`, stores only `HMAC-SHA256(server_pepper, player_credential)` in `player_credentials`, and returns the plaintext credential once over TLS. The client persists it locally (or in an `HttpOnly; Secure; SameSite=Lax` cookie if same-origin/parent-domain) and sends `Authorization: Bearer <player_credential>` on all subsequent requests. If the initialization response is lost before saving, no session or reservation was made and the client simply re-initializes; once saved, lost launch responses are recoverable via `Idempotency-Key` retry or `/history`.

### Unlimited
Client requests `POST /api/v1/sessions`. The API opens a PostgreSQL transaction, atomically claims `(player_id, 'unlimited_session_create', idempotency_key)` in `idempotency_records` (`INSERT ... ON CONFLICT DO NOTHING`, with concurrent identical requests waiting via `SELECT ... FOR UPDATE` to replay, mismatches returning `409 IDEMPOTENCY_KEY_REUSED`, and expired keys returning `409 IDEMPOTENCY_KEY_EXPIRED`), takes a transaction-scoped advisory lock (`pg_advisory_xact_lock`) for the unlimited allocator before selecting eligible unreserved questions, creates `game_sessions`, inserts seven permanent `question_reservations`, inserts seven `session_questions` (only position 1 `active` with `started_at` and `deadline_at = now_ts + 30s` derived from a single sampled `clock_timestamp()`; positions 2–7 `pending` with `NULL` deadlines), pins revisions and score version, updates `idempotency_records` to `completed`, and commits. On shortage, roll back all writes (including the `in_progress` claim) and return `QUESTION_POOL_EXHAUSTED`.

**Advisory-lock performance posture:** Keep this serialized advisory-lock strategy for the initial launch. It is safe because it prevents concurrent allocators from locking overlapping candidates and falsely reporting exhaustion, and PostgreSQL releases the transaction-scoped lock automatically on commit/rollback. Its trade-off is serializing concurrent `POST /api/v1/sessions` launches while leaving `POST /api/v1/daily/sessions`, submissions, advances, and reads completely unblocked. Concurrent launch tests against real PostgreSQL will verify disjoint reservations, accurate exhaustion cutoffs, and clean lock release under failure. Reconsider an alternative (such as `FOR UPDATE SKIP LOCKED` batching with retry) only if production telemetry shows unlimited-launch lock wait p95/p99 violating SLOs.

### Daily
`GET /api/v1/daily` returns the single published UTC puzzle. `POST /api/v1/daily/sessions` verifies player identity, atomically claims `(player_id, 'daily_session_create', idempotency_key)` in `idempotency_records`, loads the published `daily_puzzles` row, creates a player-specific `game_sessions` row referencing `daily_puzzle_id` and pinning `daily_puzzles.score_version_id`, creates seven `session_questions` (position 1 `active` with `started_at` and `deadline_at = now_ts + 30s` derived from a single sampled `clock_timestamp()`; positions 2–7 `pending` with `NULL` deadlines), updates `idempotency_records` to `completed`, and creates zero `question_reservations`. Historical reads use immutable content, mapping, and scoring versions.

### Answer, timeout sweepers, and automatic completion
Client submits an answer plus a per-attempt `Idempotency-Key`. Under deterministic row locks (`game_sessions FOR UPDATE`, then `session_questions FOR UPDATE`), the API checks `submissions` idempotency first, compares PostgreSQL `clock_timestamp()` (not transaction-start `now()`, which is stale after lock waits) against `deadline_at` before scoring, validates normalized input, and records only `incorrect`, `correct`, or `late` outcomes (with `winning_submission_id` and points added once on `correct`). On positions `1..6`, the client calls `POST /advance` (atomically claimed and persisted via `idempotency_records`) to activate the next `pending` question and start its 30-second timer using a single sampled `clock_timestamp()`. When question 7 reaches a terminal state (`correct` or `timed_out`), the server automatically completes `game_sessions` in the same transaction. Reloads and `GET` retries never extend deadlines. If a player stops sending requests, a periodic background timeout sweeper selects expired `active` candidates, locks `game_sessions` in ascending `session_id` order (`FOR UPDATE SKIP LOCKED`) before `session_questions` in ascending `position` order, rechecks state and `deadline_at <= clock_timestamp()` after locking, and resolves expired rows as `timed_out` (auto-completing if position 7). An abandonment sweeper uses the same deterministic lock order to mark long-inactive sessions `abandoned` without starting `pending` timers or releasing unlimited reservations, and an idempotency pruning job transitions expired `completed` `idempotency_records` past `IDEMPOTENCY_TTL` to `status = 'expired'` (nulling out `response_snapshot` and `response_status` via `FOR UPDATE SKIP LOCKED`) while retaining permanent lightweight tombstones (`player_id`, `operation`, `idempotency_key`, `request_hash`) so old keys can never silently execute new operations.

## Security boundaries
- Keep Supabase service-role keys, database URLs, credential HMAC pepper, signing secrets, and external API tokens in managed secrets/environment variables.
- Restrict database access to backend and controlled ingestion roles. Browser receives only public configuration.
- Validate ownership on every session read/write via verified account `player_id` or `HMAC-SHA256`-hashed anonymous `player_credential` (never store plaintext credentials in PostgreSQL or logs).
- Enforce request-size, answer-length, and rate limits. Parameterize all SQL.
- Treat imported text and player answers as untrusted data.
- Never expose canonical answers or aliases in public question, daily, or history endpoints.
- Derive time, correctness, points, and automatic completion from server/database state. Avoid logging credentials or unnecessary personal data.

## Deployment
- Vercel: React/Vite frontend and optional edge routing, with no authoritative game logic in the browser.
- Render: Express API, scheduled timeout/abandonment sweepers, and Python ingestion worker.
- Supabase Cloud: PostgreSQL and optional managed authentication.
- Separate development, staging, and production projects, credentials, and data. Use TLS, secret management, pooling, backups, health checks, structured logs, and alerting.

## Future extension
Add themed packs through pack membership without changing daily allocation; add multiplayer rooms with server-synchronized deadlines; add locale-specific aliases; add review and provenance workflows; add cross-device recovery via account linking (`auth_user_id`) and credential rotation; and consider crowd rarity only later, with minimum samples and frozen daily score snapshots. Visual effects and social sharing must not change server authority.

## Decisions versus recommendations
Approved decisions: the technology stack, 7 questions, 30 seconds, permanent one-time unlimited reservations, shared UTC daily sets, retries, server scoring, automatic completion on question 7, and manually curated rarity.
Recommendations: separate anonymous player initialization (`POST /api/v1/players/anonymous`) with hashed credentials, immutable revisions, advisory-locked unlimited allocation with concurrent testing, deterministic row locking, idempotency keys, RLS, rate limits, and separate service modules. None of these imply knowledge of Krillion's internal system.

