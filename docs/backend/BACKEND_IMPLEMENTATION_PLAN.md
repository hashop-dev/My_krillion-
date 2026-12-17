# Rocket — Backend Implementation Plan (Milestone 3A)

## 0. Status & Authoritative Inputs

This plan defines the backend architecture and implementation roadmap for Rocket, derived directly from the approved Milestone 1 specifications ([ROCKET_TECHNICAL_SPECIFICATION.md](../../ROCKET_TECHNICAL_SPECIFICATION.md), [SYSTEM_ARCHITECTURE.md](../../SYSTEM_ARCHITECTURE.md), [GAME_RULES.md](../../GAME_RULES.md), [API_CONTRACT.md](../../API_CONTRACT.md), [DATABASE_SCHEMA.md](../../DATABASE_SCHEMA.md)), Milestone 2 migrations (`0001`–`0005`), and [docs/database/ERD.md](../database/ERD.md).

- **Target runtime:** Node.js (`v24.x` LTS), Express, TypeScript, and PostgreSQL (`pg`).
- **Database authority:** All 17 tables, composite/deferred foreign keys, immutability triggers, `clock_timestamp()` invariants, `idempotency_records` functions, and `rocket_api` RLS policies implemented in `supabase/migrations/0001`–`0005` are treated as immutable contracts.

---

## 1. Technology Decisions & Trade-Offs

| Area | Recommended Choice | Alternatives Considered | Rationale & Trade-Offs |
|---|---|---|---|
| **Language** | **TypeScript** (strict mode, ESM, compiled to `dist/` via `tsc`; `tsx` for dev) | Plain JavaScript (ES modules) | Strict types align database row models, `API_CONTRACT.md` DTOs, `claim_idempotency_key` action unions (`CLAIMED \| REPLAY \| REUSED \| EXPIRED`), and submission outcomes (`incorrect \| correct \| late`). Trade-off: adds a compilation step (`tsc`) and type-maintenance overhead, which is small for a single modular Express service. |
| **HTTP Framework** | **Express 5** (`express@^5`) | Express 4, Fastify | Matches the approved Express stack. Express 5 natively forwards rejected `async` route/middleware Promises to the error handler, eliminating silent unhandled rejections and `asyncHandler` boilerplate. Trade-off: slightly newer ecosystem middleware compatibility than Express 4, though standard middleware (`cors`, `helmet`, `express-rate-limit`) is compatible. |
| **PostgreSQL Client** | **`pg` (`node-postgres`)** with raw parameterized SQL | `@supabase/supabase-js` Data API, Prisma / Drizzle ORM | Rocket relies on `pg_advisory_xact_lock`, deterministic `FOR UPDATE` / `SKIP LOCKED` row locking, `clock_timestamp()` single-sample CTEs, deferred circular constraints, and explicit `BEGIN`/`COMMIT`/`ROLLBACK` blocks—none of which PostgREST supports cleanly. `pg` avoids ORM query generation surprises while keeping SQL auditable. Trade-off: manual row-to-DTO mapping in repositories, mitigated by TypeScript interfaces and integration tests. |
| **Connection Pooling** | Singleton **`pg.Pool`** | Per-request `pg.Client`, external ORM pool | Reuses TCP/TLS connections across requests with configurable `max`, `idleTimeoutMillis`, `connectionTimeoutMillis`, and `statement_timeout`. Note: `pg_advisory_xact_lock` is transaction-scoped, so it remains safe even behind Supabase's transaction-mode pooler (`port 54329` / Supavisor), provided session-level settings and named prepared statements are avoided when pooling through PgBouncer in transaction mode. |
| **Request Validation** | **`zod`** | `joi`, `ajv` | Provides strict runtime parsing + TypeScript static inference from one schema, `.strict()` object checks to reject forged client fields (`score`, `tier`, `server_time`, `matched_mapping_id`), and clear field-level validation details. |
| **Auth & Anonymous Credentials** | Native Node `crypto` (`randomBytes(32)`, `createHmac('sha256', pepper)`, `timingSafeEqual`) + optional account JWT verification | Stateless signed JWTs for anonymous play | Matches `API_CONTRACT.md` and `player_credentials`: server issues `rk_anon_<base64url>` once and stores only `HMAC-SHA256(CREDENTIAL_HMAC_PEPPER, token)`. Stateful lookup enables immediate credential rotation, revocation, and account linking without trusting client-held state. |
| **Logging & Error Handling** | **`pino`** + `pino-http` + central Express error middleware | `winston`, `console.log` | High-throughput structured JSON logging with built-in `redact` paths to prevent ever logging `Authorization` headers, `player_credential`, `DATABASE_URL`, or secrets, plus `request_id` correlation on every log and error response. |
| **Rate Limiting** | **`express-rate-limit`** | Custom token bucket, NGINX/edge-only | Simple per-route sliding/fixed window limiters keyed by `player_id` (when authenticated) or client IP, returning standard `429 RATE_LIMITED`. Trade-off: in-memory store is per-instance; swap in a shared store (Redis/Postgres) if scaling to multiple Render instances. |
| **Testing Framework** | **`vitest`** + **`supertest`** | Jest, `node:test` | Native TypeScript/ESM execution, rich assertions, and clean sequential/isolated integration test suites against local Supabase PostgreSQL (`127.0.0.1:54322`) without Babel transforms. |

### `rocket_api` Provisioning & Connection Strategy
Migration `0005` intentionally creates `rocket_api` as **`NOLOGIN`** and **`NOBYPASSRLS`** so no database password is ever committed to Git and migrations remain safe on hosted Supabase.

1. **Out-of-band credential provisioning:**
   - **Local development:** After starting local Supabase (`npx supabase start`), a one-time setup command (executed via `psql` as `postgres`/`supabase_admin` or a documented non-committed local script) sets `ALTER ROLE rocket_api WITH LOGIN PASSWORD '<local_dev_password>';`, and `server/.env` sets `DATABASE_URL=postgresql://rocket_api:<local_dev_password>@127.0.0.1:54322/postgres`.
   - **Staging / Production (Render + Supabase):** An administrator provisions a strong environment-specific password in Supabase SQL Editor (`ALTER ROLE rocket_api WITH LOGIN PASSWORD '<vault_secret>';`) and stores the resulting `DATABASE_URL` in Render's secret environment variables.
2. **Runtime boundary:**
   - Express connects **exclusively** as `rocket_api` via `DATABASE_URL`. Because `rocket_api` has `SELECT` on content/scoring/daily tables and `SELECT, INSERT, UPDATE` (no `DELETE`/`TRUNCATE`) on runtime tables—paired with explicit `rocket_api` RLS policies—the backend cannot accidentally delete audit rows or tamper with published puzzles/score versions.
   - Editorial ingestion and daily puzzle publication (`INSERT`/`UPDATE` on `questions`, `question_revisions`, `daily_puzzles`, `puzzle_questions`, `score_versions`, `rarity_scores`) run separately through the Python ingestion/admin tooling using privileged/service credentials, never through the public API's `rocket_api` runtime role.

---

## 2. Proposed Backend Directory Structure

Keep one modular Express application under `server/` (avoiding premature microservices or heavy IoC containers):

```text
server/
├── .env.example                    # Existing environment placeholders (extend in M3B-1)
├── package.json                    # Backend dependencies, scripts (dev, build, start, test)
├── tsconfig.json                   # Strict TypeScript compiler configuration
├── vitest.config.ts                # Unit & integration test configuration
├── src/
│   ├── index.ts                    # Entry point: boot config, verify DB readiness, start HTTP & sweepers, graceful shutdown
│   ├── app.ts                      # Express app factory: helmet, cors, json limit, requestId, pino-http, routes, 404, error handler
│   ├── config/
│   │   └── env.ts                  # Zod-validated environment config (PORT, DATABASE_URL, CREDENTIAL_HMAC_PEPPER, TTLs, CORS)
│   ├── logging/
│   │   └── logger.ts               # Pino logger instance with secret/header redaction rules
│   ├── errors/
│   │   ├── appError.ts             # Typed domain error hierarchy mapped to API_CONTRACT.md HTTP status + code
│   │   └── pgErrorMapper.ts        # Translates PG SQLSTATE (23505, 23503, 23514, 23001, 40P01) -> AppError
│   ├── db/
│   │   ├── pool.ts                 # Singleton pg.Pool + health check + graceful close
│   │   └── transaction.ts          # withTransaction(pool, fn) & advisory-lock helpers
│   ├── middleware/
│   │   ├── requestContext.ts       # Assigns/propagates opaque UUID request_id
│   │   ├── auth.ts                 # Resolves player_id via HMAC-SHA256(player_credential) or account JWT
│   │   ├── idempotencyHeader.ts    # Validates required UUID Idempotency-Key + deterministic SHA-256 request_hash
│   │   ├── validate.ts             # Generic Zod params/query/body validation middleware
│   │   ├── rateLimiter.ts          # Route-specific express-rate-limit policies
│   │   └── errorHandler.ts         # Central API_CONTRACT error serializer {code, message, request_id, details?}
│   ├── schemas/
│   │   ├── common.schema.ts        # UUID, YYYY-MM-DD, cursor, pagination limit schemas
│   │   ├── player.schema.ts        # POST /players/anonymous body
│   │   ├── session.schema.ts       # POST /sessions, POST /daily/sessions, POST /advance
│   │   └── submission.schema.ts    # POST /submissions (answer length, reject forged score/timestamp fields)
│   ├── routes/
│   │   ├── index.ts                # Mounts /healthz, /readyz, and /api/v1/*
│   │   ├── players.routes.ts       # /api/v1/players/*
│   │   ├── daily.routes.ts         # /api/v1/daily and /api/v1/daily/sessions
│   │   └── sessions.routes.ts      # /api/v1/sessions/* and /api/v1/history
│   ├── controllers/
│   │   ├── players.controller.ts   # HTTP parse -> identity service -> 201 JSON
│   │   ├── daily.controller.ts     # Public daily read & daily session launch
│   │   ├── sessions.controller.ts  # Unlimited launch, GET /current, POST /advance, GET /history
│   │   └── submissions.controller.ts # POST /submissions
│   ├── services/
│   │   ├── identity.service.ts     # Anonymous credential generation/HMAC hashing, validation, rotation/linking hooks
│   │   ├── allocation.service.ts   # Advisory-locked unlimited allocation vs non-reserving daily launch
│   │   ├── session.service.ts      # State machine (pending->active->correct|timed_out), lazy timeout, advance, auto-complete
│   │   ├── validation.service.ts   # Unicode NFKC normalization, exact canonical & approved-alias matching
│   │   ├── scoring.service.ts      # Lookup points in pinned score_version_id (rarity_scores)
│   │   ├── history.service.ts      # Keyset-paginated owner session summaries
│   │   └── sweeper.service.ts      # Periodic timeout sweeper, abandonment sweeper, and idempotency snapshot pruner
│   ├── repositories/
│   │   ├── player.repo.ts          # players & player_credentials SQL
│   │   ├── idempotency.repo.ts     # SQL calls to claim_idempotency_key, complete_idempotency_key, prune_expired_idempotency_snapshots
│   │   ├── daily.repo.ts           # daily_puzzles & puzzle_questions queries
│   │   ├── session.repo.ts         # game_sessions, question_reservations, session_questions queries & row locks
│   │   ├── answer.repo.ts          # entities, accepted_aliases, question_answers, rarity_scores queries
│   │   └── submission.repo.ts      # submissions insert/replay & history cursor queries
│   └── workers/
│       └── scheduler.ts            # Interval runner (with overlap guard) invoking sweeper.service.ts
└── tests/
    ├── helpers/
    │   ├── db.ts                   # Test pool, admin fixture helper, clean TRUNCATE reset between suites
    │   └── app.ts                  # Supertest app builder against local Supabase DB
    ├── unit/                       # Pure normalization, hashing, request_hash, error mapping, schema validation
    ├── integration/                # Full HTTP + PostgreSQL tests for every endpoint, RLS isolation, and sweepers
    └── concurrency/                # Parallel Promise.all HTTP/DB tests (launches, double-correct, timeout race, idempotency)
```

### Layer Responsibilities
- **Routes & Middleware:** Wire HTTP paths, enforce rate limits, generate `request_id`, authenticate caller (`player_id`), validate `Idempotency-Key` & request payloads via Zod, and enforce strict JSON body sizes.
- **Controllers:** Thin adapters extracting validated inputs (`req.playerId`, `req.idempotency`, `req.validated`) and returning exact `API_CONTRACT.md` response DTOs; zero SQL or business rules.
- **Services:** Own transaction boundaries (`withTransaction`), lock ordering, state transitions, normalization, scoring, automatic completion, and sweeper coordination.
- **Repositories:** Execute parameterized SQL queries (`$1, $2, ...`) against a passed `PoolClient` (for transactional consistency) or `Pool` (for read-only endpoints). Never format SQL strings dynamically.
- **Errors & Logging:** Map PostgreSQL constraints and domain failures into safe, non-leaking `{code, message, request_id, details?}` responses.

---

## 3. Database Integration Strategy

1. **Explicit Transaction Wrapper (`withTransaction`):**
   - Checks out one `PoolClient`, executes `BEGIN`, runs the service callback, executes `COMMIT` on success or `ROLLBACK` on any thrown error, and always calls `client.release()` in `finally`.
2. **Restricted `rocket_api` Role & RLS:**
   - Every query runs as `rocket_api` (`NOBYPASSRLS`). Because `0005` grants `rocket_api` explicit table privileges and RLS policies while revoking all access from `anon`/`authenticated`/`PUBLIC`, the Express server has exact least-privilege access. Any attempt by a bug in backend code to `DELETE` reservations, `session_questions`, or `idempotency_records`, or `UPDATE` published puzzles/score versions, is blocked at the PostgreSQL layer.
3. **Atomic Idempotency (`idempotency_records` & `submissions`):**
   - For `unlimited_session_create`, `daily_session_create`, and `session_advance`, the service starts the transaction and immediately calls `SELECT * FROM public.claim_idempotency_key($1, $2, $3, $4, $5)` **before** taking the advisory lock or mutating any session row:
     - `REPLAY` -> immediately `COMMIT`/release and return stored `response_status` + `response_snapshot`.
     - `REUSED` -> throw `409 IDEMPOTENCY_KEY_REUSED`.
     - `EXPIRED` -> throw `409 IDEMPOTENCY_KEY_EXPIRED`.
     - `CLAIMED` -> execute the operation, call `public.complete_idempotency_key(...)` with the exact public response payload, and `COMMIT`. Any thrown error (e.g., `409 QUESTION_POOL_EXHAUSTED`, `409 SESSION_NOT_READY`) rolls back both the operation and the `in_progress` claim.
   - For `POST /submissions`, idempotency stays scoped to `(session_question_id, idempotency_key)` inside `submissions`, checked **first** after locking `game_sessions` and `session_questions`.
4. **PostgreSQL Constraint Error Mapping (`pgErrorMapper.ts`):**
   - Never silently swallow SQL errors. Map specific constraint names and SQLSTATEs cleanly:
     - `23505` (`unique_violation`):
       - `submissions_one_correct_uidx` -> `409 QUESTION_ALREADY_RESOLVED`
       - `submissions_question_idempotency_key` -> concurrent same-key race recovery (re-read `submissions` or `409 IDEMPOTENCY_KEY_REUSED`)
       - `question_reservations_pkey` -> `503 SERVICE_UNAVAILABLE` / retryable conflict (never expected when advisory lock is held; logged as high-severity alert)
     - `23503` (`foreign_key_violation`), `23514` (`check_violation`), `23001` (`restrict_violation`) -> explicit `409` domain conflict or `500 INTERNAL_ERROR` (never exposing table/constraint internals to clients).
     - `40P01` (`deadlock_detected`) / `55P03` (`lock_not_available`) -> safe `503 SERVICE_UNAVAILABLE` after rollback.
5. **Deferred Constraints Handling:**
   - Migrations `0002`, `0004`, and `0005` use `DEFERRABLE INITIALLY DEFERRED` for `questions_current_revision_fkey`, `session_questions_winning_submission_fkey`, bidirectional `session_questions` ↔ `question_reservations` triggers, and `daily_puzzles_require_seven_questions_trg`.
   - Backend services insert/update related rows in one transaction and let PostgreSQL validate deferred constraints cleanly at `COMMIT`. Services **must never** issue `SET CONSTRAINTS ALL IMMEDIATE` mid-transaction without resetting to `DEFERRED` (doing so would cause subsequent deferred inserts in the same transaction to fail prematurely, as observed during Milestone 2 verification).
6. **Concurrent Request Serialization & Deadlock Avoidance:**
   - **Unlimited allocation:** Acquires `SELECT pg_advisory_xact_lock(<UNLIMITED_ALLOC_LOCK_KEY>)` *after* `claim_idempotency_key` returns `'CLAIMED'` and *before* counting/selecting 7 eligible unreserved questions.
   - **Gameplay endpoints & sweepers:** Always lock **`game_sessions` (`FOR UPDATE`) first**, then **`session_questions` in ascending `position` order (`FOR UPDATE`)**. Multi-session sweepers lock `game_sessions` in **ascending `session_id` order** using `FOR UPDATE OF game_sessions SKIP LOCKED`, then `session_questions` in ascending `position` order, then recheck `status`/`state`/`deadline_at <= clock_timestamp()` after locking.
7. **PostgreSQL Wall-Clock Deadlines (`clock_timestamp()`):**
   - Never use `Date.now()` in Node.js or `now()` / `transaction_timestamp()` in SQL for deadlines or expirations.
   - Question activation (`started_at`, `deadline_at`) in unlimited launch, daily launch, and `/advance` computes both timestamps from a single sampled `clock_timestamp()` (`WITH ts AS (SELECT clock_timestamp() AS now_ts)`) inside SQL.
   - Submission deadline checks (`clock_timestamp() >= deadline_at`), `received_at`, `resolved_at`, and `completed_at` evaluate `clock_timestamp()` **after** row locks are acquired.

---

## 4. API Implementation Sequence & Specification Ambiguities

### Ordered Implementation Sequence (Dependencies Bottom-Up)

1. **Infrastructure & Health (`GET /healthz`, `GET /readyz`)**
   - Env validation (including configurable `IDEMPOTENCY_TTL_HOURS=24`, `SESSION_ABANDON_AFTER_HOURS=24`, `TIMEOUT_SWEEPER_INTERVAL_MS=5000`, `ABANDONMENT_SWEEPER_INTERVAL_MS=60000`, `IDEMPOTENCY_PRUNE_INTERVAL_MS=3600000`, `ANSWER_MAX_CODE_POINTS=200`), Pino logger, `pg.Pool`, `withTransaction`, `errorHandler`, `GET /healthz` (process liveness), `GET /readyz` (`SELECT 1` as `rocket_api`).
2. **Player Identity (`POST /api/v1/players/anonymous` + Auth Middleware)**
   - Dependency for all authenticated/anonymous endpoints. Creates `players` + `HMAC-SHA256` hashed `player_credentials`, returns `player_credential` once, and provides `Authorization: Bearer <credential>` middleware resolving `req.playerId` via constant-time comparison (`players.status = 'active'` and `player_credentials.status = 'active'`). Account linking and credential rotation endpoints are deferred.
3. **Daily Challenge Public Read (`GET /api/v1/daily`)**
   - Public read-only lookup returning all 7 ordered public prompts of `published` `daily_puzzles` for requested/current UTC date (`404 DAILY_CHALLENGE_UNAVAILABLE` if none). Does not create a session or start any timer. Never returns answers, aliases, rarity mappings, or hidden metadata.
4. **Daily Challenge Session Launch (`POST /api/v1/daily/sessions`)**
   - Depends on Auth Middleware + `idempotency.repo` + `daily.repo` + `session.repo`. Atomically claims `daily_session_create`, verifies published puzzle, creates an independent `game_sessions` (`mode = 'daily'`) + 7 `session_questions` (pos 1 `active` with single-sampled `clock_timestamp()`, pos 2–7 `pending`), completes idempotency record, returns pos 1 public prompt. Zero `question_reservations`; multiple independent daily sessions per player per puzzle are allowed and appear separately in `/history`.
5. **Unlimited Session Launch (`POST /api/v1/sessions`)**
   - Depends on Auth Middleware + `idempotency.repo` + `allocation.service`. Atomically claims `unlimited_session_create`, defaults omitted `locale` to `'en'` (returning `422 UNSUPPORTED_LOCALE` for unsupported locales), takes `pg_advisory_xact_lock`, selects 7 distinct approved questions excluding `question_reservations` (with approved revisions & at least one approved `question_answers` mapping), locks candidates, inserts `game_sessions`, 7 `question_reservations`, and 7 `session_questions` (pos 1 `active`, pos 2–7 `pending`), completes idempotency record. Rolls back completely on `< 7` eligible questions (`409 QUESTION_POOL_EXHAUSTED` with `required_count: 7, available_count`).
6. **Resume / Current Question & Lazy Timeout (`GET /api/v1/sessions/:session_id/current`)**
   - Depends on Auth Middleware + `session.service` (including shared auto-completion helper). Verifies ownership (`404 SESSION_NOT_FOUND` for missing/unowned). Under `game_sessions FOR UPDATE` -> `session_questions FOR UPDATE`, atomically resolves expired `active` questions (`clock_timestamp() >= deadline_at` -> `timed_out`, invoking shared auto-completion if position 7) without ever extending deadlines.
7. **Answer Validation, Scoring, Submission & Auto-Completion (`POST /api/v1/sessions/:session_id/questions/:position/submissions`)**
   - Depends on `session.service` + `validation.service` + `scoring.service`. Under deterministic locks: checks `submissions` idempotency first (`REPLAY` / `IDEMPOTENCY_KEY_REUSED`), validates session `active` and `position` active, evaluates `clock_timestamp() >= deadline_at` before matching (`late` -> `0` points, marks `timed_out`, auto-completes if pos 7), normalizes answer (UTF-8, NFKC, trim, collapse internal whitespace, case-insensitive, min 1 char after trim, max 200 Unicode code points; no fuzzy/semantic matching or aggressive punctuation/accent stripping), matches canonical + approved aliases + configured variants (`incorrect` -> `0` points, `retry_allowed: true`; `correct` -> scores from `rarity_scores` in pinned `score_version_id`, sets `winning_submission_id`, increments `total_score`, invokes shared auto-completion on pos 7).
8. **Question Advancement (`POST /api/v1/sessions/:session_id/advance`)**
   - Depends on `idempotency.repo` + `session.service`. Claims `session_advance`, locks `game_sessions` -> `session_questions`, validates optional `expected_position` (`409 POSITION_CONFLICT`), resolves expired current `active` question as `timed_out` if `clock_timestamp() >= deadline_at` (invoking shared auto-completion if pos 7), ensures current position is terminal (`409 SESSION_NOT_READY` if still `active` before deadline), activates `position + 1` with single-sampled `clock_timestamp()`, completes idempotency record.
9. **Session History (`GET /api/v1/history`)**
   - Depends on Auth Middleware + `history.service`. Keyset cursor pagination over `game_sessions` owned by `req.playerId` (`limit` 1..50, default 20), returning summaries only (including each independent daily attempt separately; never answers or aliases).
10. **Background Workers (`sweeper.service.ts` + `scheduler.ts`)**
    - Timeout sweeper (`5s` default, `active` rows past `deadline_at`, invoking shared auto-completion on position 7), abandonment sweeper (`60s` default, `active` sessions past `SESSION_ABANDON_AFTER=24h`), and idempotency snapshot pruner (`1h` default, `prune_expired_idempotency_snapshots`).

### Confirmed Product & Operational Decisions
- **Daily sessions:** A player may create multiple independent sessions for the same daily puzzle; all attempts appear separately in `/history` (no one-session-per-player-per-puzzle restriction).
- **Daily challenge visibility:** `GET /api/v1/daily` returns all seven public prompts without creating a session or starting a timer; `POST /api/v1/daily/sessions` creates the timed session. Never exposes answers, aliases, rarity mappings, or hidden metadata.
- **Completion response DTO:** Whenever a session completes (via `POST /submissions`, `GET /current`, `POST /advance`, or background timeout sweep), the response uses `{session_id, status: "completed", completed_at, final_score, score_version, outcomes}`, where `outcomes` contains seven ordered entries `{position, outcome, score_awarded, score_total}` using only terminal public outcomes (`correct | timed_out`), never exposing canonical answers or aliases.
- **Answer normalization:** Validated UTF-8, Unicode NFKC, trim leading/trailing whitespace, collapse repeated internal whitespace, case-insensitive comparison against canonical answers, approved aliases, and explicitly configured formatting/spelling variants only; min `1` character after trimming (`422 ANSWER_REQUIRED`), max `200` Unicode code points (`413 ANSWER_TOO_LONG`); no fuzzy/semantic matching and no aggressive punctuation/accent stripping.
- **Locale:** Default `'en'`; unsupported locale returns `422 UNSUPPORTED_LOCALE`.
- **Authentication:** `Authorization: Bearer <credential>` with Node.js `crypto` (`HMAC-SHA256` + `timingSafeEqual`); never log or persist plaintext credentials; account linking and credential rotation endpoints deferred.
- **Operational defaults (environment-configurable):** `IDEMPOTENCY_TTL = 24 hours`, `SESSION_ABANDON_AFTER = 24 hours`, timeout sweeper `5 seconds`, abandonment sweeper `60 seconds`, idempotency snapshot pruning `1 hour`, max answer length `200` Unicode code points.

### Remaining Open Configuration Details
1. Exact per-route rate-limit thresholds (`429 RATE_LIMITED`).
2. `GET /api/v1/history` prompt detail level in session summaries.
3. Deployment origin topology (CORS allowlist for Vercel frontend -> Render API).

---

## 5. Security & Reliability Plan

- **Anonymous Credentials & Hashing:** Generate 256-bit CSPRNG tokens (`crypto.randomBytes(32)` -> `rk_anon_<base64url>`). Compute `HMAC-SHA256(CREDENTIAL_HMAC_PEPPER, rawToken)` server-side; store only the hex/base64 digest in `player_credentials.credential_hash`. Never store plaintext tokens in DB, `response_snapshot`, or logs. Validate using exact hash lookup + constant-time checks (`crypto.timingSafeEqual`) on active, non-expired credentials of active players.
- **Secure Credential Delivery:** Return `player_credential` over HTTPS (`TLS`) strictly once in `201 POST /api/v1/players/anonymous`. Never echo it in errors, `GET` responses, or `idempotency_records`.
- **Input Validation:** Validate params, query strings, headers (`Idempotency-Key` UUIDv4, `Authorization`), and bodies with strict Zod schemas (`.strict()` rejecting extra keys so forged `score`, `tier`, `server_time`, or `status` fields fail fast with `400 INVALID_REQUEST`). Enforce Express JSON body limit (e.g. `16kb`) and explicit answer byte/character limits (`413 ANSWER_TOO_LONG`).
- **SQL Injection Prevention:** 100% parameterized queries (`$1, $2, ...`) via `pg`; zero string interpolation of user input or dynamic identifiers.
- **Rate Limiting:** Tiered `express-rate-limit` middleware: strict cap on `POST /players/anonymous` (anti-sybil/DB-bloat), moderate cap on session launches, and per-player/per-session burst cap on `POST /submissions` (preventing brute-force dictionary guessing within the 30s window).
- **Request Logging:** Pino structured logs with `request_id`, HTTP method/path, status code, duration, `player_id` (pseudonymous UUID), and `session_id`; redact `authorization`, `cookie`, `player_credential`, and raw `answer` (or log only hash/length if privacy-minimized).
- **Error Responses:** Uniform `{code, message, request_id, details?}` envelope matching `API_CONTRACT.md`. Production `500`/`503` responses return generic safe messages + `request_id` only, never stack traces, SQL queries, constraint names, or answer keys.
- **Secrets & Environment Variables:** Validate all required secrets at boot (`DATABASE_URL`, `CREDENTIAL_HMAC_PEPPER`, `SUPABASE_URL`; optional `SUPABASE_SECRET_KEY` only if server-side Supabase Auth verification is active). Never expose `server/.env` or secrets to frontend bundles.
- **CORS & Security Headers:** Use `helmet()` for security headers and strict `cors({ origin: allowedOrigins, credentials: ... })` allowlisting only configured Rocket frontend origin(s).
- **Transaction Rollback & Retries:** `withTransaction` guarantees `ROLLBACK` on any error before releasing the `pg` client; `pg_advisory_xact_lock` releases automatically on rollback. Duplicate launches/advances replay safely via `idempotency_records`; duplicate submission attempts replay safely via `submissions (session_question_id, idempotency_key)`.

---

## 6. Testing Strategy

Run unit tests without a DB, and run integration + concurrency tests against the **real local Supabase PostgreSQL** (`127.0.0.1:54322`) using `rocket_api` for runtime calls and `postgres`/`supabase_admin` strictly for test fixture setup and `TRUNCATE` cleanup (reusing the test patterns established in Migrations `0001`–`0005`):

1. **Unit Tests (`tests/unit/`):**
   - Answer normalization (NFKC, whitespace, case-folding, punctuation stripping), SHA-256 `request_hash` canonicalization, Zod schema strictness (`400`/`413`/`422`), HMAC credential hashing, and `pgErrorMapper` SQLSTATE translations.
2. **Database & RLS Integration Tests (`tests/integration/`):**
   - Connect as `rocket_api` (via local `LOGIN` test role provisioning) and verify all runtime queries work under `NOBYPASSRLS` while unauthorized mutations (`DELETE`, modifying published daily puzzles/score versions) fail.
   - Verify `anon`/`authenticated` roles remain completely blocked from private tables and functions.
3. **API Contract Tests (`tests/integration/` via `supertest`):**
   - Validate status codes, headers, response schemas, and non-leaking error shapes (`400`, `401`, `404` non-enumerating, `409`, `413`, `422`, `429`) across every endpoint in `API_CONTRACT.md`.
   - Assert zero canonical answers, aliases, or `player_credential` leaks in any response or `response_snapshot`.
4. **Authentication Tests:**
   - Anonymous initialization -> Bearer auth -> invalid/revoked/expired credential (`401 AUTH_REQUIRED`) -> ownership mismatch (`404 SESSION_NOT_FOUND` non-enumerating).
5. **Idempotency Tests:**
   - Replay identical `POST /sessions`, `POST /daily/sessions`, `POST /advance`, and `POST /submissions` (`200`/`201` exact replay).
   - Mismatched payload with same key (`409 IDEMPOTENCY_KEY_REUSED`).
   - Expired key before and after `prune_expired_idempotency_snapshots` (`409 IDEMPOTENCY_KEY_EXPIRED`).
   - Rollback of failed launch (`QUESTION_POOL_EXHAUSTED`) releases claim so a retry succeeds once questions are available.
6. **Concurrent Request Tests (`tests/concurrency/` using parallel `Promise.all` HTTP requests):**
   - `N` concurrent `POST /api/v1/sessions` launches: (a) pool `>= 7*N` -> all succeed with pairwise disjoint questions; (b) pool `< 7*N` -> exact `floor(avail/7)` succeed, rest fail `409 QUESTION_POOL_EXHAUSTED` with zero partial reservations.
   - Concurrent `POST /sessions` / `POST /daily/sessions` / `POST /advance` with identical `Idempotency-Key` -> claimer executes once, concurrent caller waits and receives identical `REPLAY` (and `REUSED` on mismatched body).
   - Two simultaneous correct `POST /submissions` -> exact 1 winner (`200 correct`) and 1 `409 QUESTION_ALREADY_RESOLVED`, `total_score` incremented once.
   - Two simultaneous incorrect `POST /submissions` -> both recorded as `incorrect` (`0` pts, `retry_allowed: true`).
   - Correct submission racing near `deadline_at` against lazy/background timeout -> post-lock `clock_timestamp() >= deadline_at` always yields `late` (`0` pts).
7. **Timer & Sweeper Tests:**
   - Position 1 active at launch (`deadline_at - started_at == 30s`), positions 2–7 `pending` with `NULL` deadlines.
   - Repeated `GET /current` and wrong answers never extend `deadline_at`.
   - Lazy timeout on `GET /current`, `POST /submissions`, and `POST /advance`; background timeout sweeper auto-completing position 7; abandonment sweeper leaving unlimited `question_reservations` permanent.
8. **Unlimited Reservation & Daily Consistency Tests:**
   - Abandoned/timed-out unlimited questions remain permanently unavailable to subsequent launches; daily sessions never create `question_reservations`, pin `daily_puzzles.score_version_id`, and allow overlap with unlimited reservations.

---

## 7. Implementation Milestones (Milestone 3B Roadmap)

Each milestone is independently testable before moving to the next:

### M3B-1: Server Bootstrap, Config, Logging, Pool & Health
- **Objective:** Initialize `server/` TypeScript + Express 5 skeleton, environment validation, `rocket_api` connection pool, structured logging, error handler, and health probes.
- **Files:** `server/package.json`, `server/tsconfig.json`, `server/vitest.config.ts`, `server/.env.example` (updated with `CREDENTIAL_HMAC_PEPPER`, `IDEMPOTENCY_TTL_HOURS=24`, `SESSION_ABANDON_AFTER_HOURS=24`, `TIMEOUT_SWEEPER_INTERVAL_MS=5000`, `ABANDONMENT_SWEEPER_INTERVAL_MS=60000`, `IDEMPOTENCY_PRUNE_INTERVAL_MS=3600000`, `ANSWER_MAX_CODE_POINTS=200`, `CORS_ORIGIN`, `LOG_LEVEL`), `server/src/config/env.ts`, `server/src/logging/logger.ts`, `server/src/errors/*`, `server/src/db/*`, `server/src/middleware/{requestContext,errorHandler,validate}.ts`, `server/src/app.ts`, `server/src/index.ts`.
- **Functionality:** Env validation with confirmed operational defaults, Pino secret redaction, `pg.Pool` + `withTransaction`, `GET /healthz` and `GET /readyz`.
- **Dependencies:** Local Supabase running with Migrations `0001`–`0005` and local `rocket_api` login password configured out-of-band.
- **Acceptance Criteria:** Server boots cleanly as `rocket_api`, `GET /readyz` returns `200`, secrets are redacted in logs, and `tsc --noEmit` passes.
- **Tests:** Unit tests for `env.ts`, `pgErrorMapper.ts`, `errorHandler.ts`; integration test for `GET /readyz` and `withTransaction` rollback.

### M3B-2: Anonymous Player Initialization & Auth Middleware
- **Objective:** Implement `POST /api/v1/players/anonymous` and Bearer credential authentication middleware.
- **Files:** `server/src/schemas/player.schema.ts`, `server/src/repositories/player.repo.ts`, `server/src/services/identity.service.ts`, `server/src/controllers/players.controller.ts`, `server/src/routes/players.routes.ts`, `server/src/middleware/{auth,rateLimiter}.ts`.
- **Functionality:** Generate UUIDv4 `player_id` + 256-bit `rk_anon_...` credential, store `HMAC-SHA256` digest in `player_credentials`, authenticate `Authorization: Bearer <credential>` via constant-time comparison (`crypto.timingSafeEqual`), reject invalid/revoked/expired credentials with `401 AUTH_REQUIRED`. (Account linking and credential rotation endpoints remain deferred.)
- **Dependencies:** M3B-1.
- **Acceptance Criteria:** Plaintext credentials never appear in DB or logs; `401` returned for missing/invalid/revoked tokens.
- **Tests:** Unit tests for CSPRNG formatting & HMAC hashing; integration tests for player creation, valid auth, revoked/expired credential rejection, and rate limiting.

### M3B-3: Public Daily Read & Daily Session Creation
- **Objective:** Implement `GET /api/v1/daily` and `POST /api/v1/daily/sessions` with atomic `idempotency_records`.
- **Files:** `server/src/repositories/{daily.repo,idempotency.repo,session.repo}.ts`, `server/src/middleware/idempotencyHeader.ts`, `server/src/schemas/session.schema.ts`, `server/src/services/allocation.service.ts`, `server/src/controllers/daily.controller.ts`, `server/src/routes/daily.routes.ts`.
- **Functionality:** Read published UTC daily puzzle returning all 7 public prompts without starting a timer (`404 DAILY_CHALLENGE_UNAVAILABLE` if missing); claim `daily_session_create`, create an independent `game_sessions` row pinning `daily_puzzle_id` and `score_version_id` (allowing multiple daily sessions per player), insert 7 `session_questions` (pos 1 `active` with single-sampled 30s `clock_timestamp()`, pos 2–7 `pending`), zero `question_reservations`.
- **Dependencies:** M3B-2.
- **Acceptance Criteria:** Same UTC date returns identical prompts; daily session pins puzzle revisions and score version; multiple daily attempts per player succeed independently; concurrent duplicate `POST /daily/sessions` replays cleanly.
- **Tests:** Integration & concurrency tests for `GET /daily`, `POST /daily/sessions`, multiple daily sessions per player, idempotency replay/reuse/expiry, and zero reservations created.

### M3B-4: Unlimited Session Creation (Advisory-Locked Atomic Allocation)
- **Objective:** Implement `POST /api/v1/sessions` with `pg_advisory_xact_lock` and permanent reservations.
- **Files:** Extend `allocation.service.ts`, `session.repo.ts`, `sessions.controller.ts`, `sessions.routes.ts`.
- **Functionality:** Claim `unlimited_session_create`, default `locale` to `'en'` (`422 UNSUPPORTED_LOCALE` on unsupported locales), take `pg_advisory_xact_lock`, select 7 distinct approved questions excluding `question_reservations`, create session + 7 `question_reservations` + 7 `session_questions` (pos 1 `active`, pos 2–7 `pending`), complete idempotency claim; roll back all writes and return `409 QUESTION_POOL_EXHAUSTED` with counts on shortage.
- **Dependencies:** M3B-3.
- **Acceptance Criteria:** Exhausted pool commits zero rows (including releasing `in_progress` idempotency claim); concurrent launches never reserve overlapping questions; unsupported locale returns `422 UNSUPPORTED_LOCALE`.
- **Tests:** Multi-connection concurrency tests for `N` parallel launches (`pool >= 7*N`, `pool < 7*N`, mixed daily+unlimited, and claim rollback recovery).

### M3B-5: Session Resume (`GET /current`), Answer Validation, Scoring, Submissions & Shared Auto-Completion
- **Objective:** Implement `GET /api/v1/sessions/:session_id/current`, `POST /api/v1/sessions/:session_id/questions/:position/submissions`, and the shared automatic completion helper on question 7.
- **Files:** `server/src/schemas/submission.schema.ts`, `server/src/repositories/{answer.repo,submission.repo}.ts`, `server/src/services/{validation.service,scoring.service,session.service}.ts`, `server/src/controllers/submissions.controller.ts`.
- **Functionality:** Ownership verification (`404 SESSION_NOT_FOUND`), deterministic lock ordering (`game_sessions` -> `session_questions`), lazy timeout resolution, submission idempotency replay/conflict, post-lock `clock_timestamp()` deadline enforcement, exact normalization (UTF-8, NFKC, trim, collapse internal whitespace, case-insensitive, min 1 char, max 200 code points, no fuzzy matching or aggressive punctuation/accent stripping), `rarity_scores` lookup, `winning_submission_id` update, and shared single-transaction auto-completion returning `{session_id, status: "completed", completed_at, final_score, score_version, outcomes}` (`outcomes` = 7 ordered `{position, outcome, score_awarded, score_total}`).
- **Dependencies:** M3B-4.
- **Acceptance Criteria:** All 5 submission concurrency scenarios behave per `API_CONTRACT.md` & `DATABASE_SCHEMA.md`; reloads never extend timers; position 7 terminal outcome auto-completes session via shared helper.
- **Tests:** Unit tests for normalization (NFKC, whitespace, 200 code points); integration & concurrency tests for double-correct race, double-incorrect retries, correct-vs-timeout race, lazy timeout, auto-completion DTO shape, and zero answer-key exposure.

### M3B-6: Question Advancement & History Endpoints
- **Objective:** Implement `POST /api/v1/sessions/:session_id/advance` and `GET /api/v1/history`.
- **Files:** `server/src/services/history.service.ts`, updates to `submission.repo.ts`, `session.service.ts`, `sessions.controller.ts`, `sessions.routes.ts`.
- **Functionality:** Claim `session_advance`, validate `expected_position`, lazily resolve expired `active` question (reusing shared auto-completion if pos 7), activate `position + 1` with single-sampled `clock_timestamp()`, complete idempotency claim; cursor-paginated `GET /history` filtered by `mode` (`unlimited | daily`), returning summaries only with each daily attempt listed separately.
- **Dependencies:** M3B-5.
- **Acceptance Criteria:** Cannot advance while current question is `active` before deadline (`409 SESSION_NOT_READY`); stale `expected_position` returns `409 POSITION_CONFLICT`; history lists independent daily attempts separately.
- **Tests:** Integration & concurrency tests for `/advance` idempotency, lazy timeout on advance, `POSITION_CONFLICT`, `SESSION_NOT_READY`, and `/history` cursor pagination/ownership isolation.

### M3B-7: Background Sweepers & Final End-to-End Verification
- **Objective:** Implement periodic timeout sweeper (`5s`), abandonment sweeper (`60s`, `SESSION_ABANDON_AFTER=24h`), and idempotency snapshot pruner (`1h`).
- **Files:** `server/src/repositories/sweeper.repo.ts`, `server/src/workers/{timeoutSweeper,abandonmentSweeper,idempotencyPruner,workerManager}.ts`, updates to `server/src/config/env.ts`, `server/.env.example`, and `server/src/index.ts`.
- **Functionality:** Deterministic `SKIP LOCKED` timeout sweeper (`active` rows past `deadline_at`, reusing shared auto-completion on position 7), abandonment sweeper (`active` sessions past `SESSION_ABANDON_AFTER`, updating unlimited `question_reservations.reservation_status = 'abandoned'` without releasing reservations), `prune_expired_idempotency_snapshots` runner, and `workerManager` lifecycle coordination (non-overlapping per-worker execution, duplicate-start prevention, independent error isolation, and graceful shutdown awaiting in-flight runs).
- **Dependencies:** M3B-6.
- **Acceptance Criteria:** Sweepers never deadlock with live requests, handle silent position-7 timeouts via shared auto-completion, preserve unlimited reservations on abandonment, and prune expired idempotency snapshots without deleting tombstones.
- **Tests:** Integration & concurrency tests simulating silent player abandonment, position-7 background timeout auto-completion, and concurrent `SKIP LOCKED` pruning under active row locks.
