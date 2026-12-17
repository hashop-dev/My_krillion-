# API Contract

## Conventions
Base path `/api/v1`; HTTPS outside local development; JSON UTF-8; opaque UUIDs; timestamps are UTC ISO 8601. Authenticated players use account bearer tokens (`Authorization: Bearer <jwt>`). Anonymous play uses a persistent pseudonymous player identity initialized once via `POST /api/v1/players/anonymous` and sent as `Authorization: Bearer <player_credential>`. Mutations require an `Idempotency-Key` UUID header (except `POST /api/v1/players/anonymous`, which does not persist plaintext secrets for replay). Server owns time, answer keys, correctness, rarity, score, ordering, and automatic completion. Never expose canonical answers, aliases, or credentials in responses, snapshots, or logs.

Errors use `{code, message, request_id, details?}`; details must not contain answer keys or credentials.

## Initialize anonymous player
`POST /api/v1/players/anonymous`

Purpose: Create a pseudonymous `player_id` and high-entropy `player_credential` *before* creating any game session so lost launch responses never orphan paid/reserved sessions.

Headers: No auth required. Request: `{privacy_version?: string}` (or `{}`).

`201` response: `{player_id, player_credential, created_at, privacy_version}`.

Credential lifecycle and security rules:
- **Generation:** Server generates UUIDv4 `player_id` and a 256-bit (32-byte) CSPRNG secret (`crypto.randomBytes(32)`), formatted with a non-secret prefix (e.g., `rk_anon_<base64url>`).
- **Storage:** Server persists only `HMAC-SHA256(server_pepper, player_credential)` in `player_credentials`; plaintext credentials are never written to PostgreSQL, `response_snapshot`, or logs. Frontend persists `player_credential` securely in client storage (or an `HttpOnly; Secure; SameSite=Lax` cookie if API and frontend share an origin/parent domain) prior to calling session launch endpoints.
- **Validation:** Every authenticated anonymous request passes `Authorization: Bearer <player_credential>`. The backend computes `HMAC-SHA256(server_pepper, token)`, looks up the `active`, non-expired `player_credentials` row, verifies `players.status = 'active'`, and binds `player_id` via constant-time checks.
- **Recovery limitations:** Because plaintext credentials are never stored server-side, clearing browser storage, using private browsing, or switching devices permanently loses access to unlinked anonymous identities. If the `POST /api/v1/players/anonymous` HTTP response itself drops before the client persists it, no session or question reservation was created, so the client simply calls `POST /api/v1/players/anonymous` again. Once saved, lost `POST /api/v1/sessions` or `POST /api/v1/daily/sessions` responses are recovered via `Idempotency-Key` retry, `GET /api/v1/history`, or `GET /api/v1/sessions/{session_id}/current`.
- **Rotation and account linking:** Supported in schema (`players.auth_user_id`, `player_credentials.status`), with dedicated rotation/linking API endpoints deferred until a post-MVP milestone.

Errors: `400 INVALID_REQUEST`; `429 RATE_LIMITED`; `503 SERVICE_UNAVAILABLE`.

## Start an unlimited session
`POST /api/v1/sessions`

Purpose: Atomically allocate seven unlimited questions and create a launch using the unlimited reservation allocator.

Headers: `Authorization: Bearer <token>` (account JWT or anonymous `player_credential`); `Idempotency-Key` UUID.

Request: `{mode:"unlimited", locale?:string}` (omitted `locale` defaults to `"en"`).

`201` response: `{session_id, mode:"unlimited", status:"active", position:1, total_questions:7, score:0, score_version, server_time, deadline_at, current_question:{question_id,revision,prompt,category,position}}`. No answer data and no `session_credential`.

Rules/errors: Server atomically claims `(player_id, 'unlimited_session_create', idempotency_key)` in `idempotency_records` *before* acquiring the unlimited allocator advisory lock and reserving seven questions in one PostgreSQL transaction. Only the claiming transaction executes the launch; concurrent identical requests wait for the claimer and replay its saved `201` response, payload mismatches return `409 IDEMPOTENCY_KEY_REUSED`, and keys past `expires_at` (`IDEMPOTENCY_TTL`, including pruned permanent tombstones) return `409 IDEMPOTENCY_KEY_EXPIRED` without ever re-executing. Only position 1 starts `active` with `started_at` and `deadline_at` (`now_ts + 30s`) derived from a single sampled `clock_timestamp()`, while positions 2–7 start `pending` with no deadline. On `409 QUESTION_POOL_EXHAUSTED` (with `required_count` and `available_count`), the entire transaction—including the `in_progress` idempotency claim—rolls back with no partial session or reservation. `401 AUTH_REQUIRED`; `422 UNSUPPORTED_LOCALE`; `429 RATE_LIMITED`; `503 SERVICE_UNAVAILABLE` after rollback.

## Start a daily challenge session
`POST /api/v1/daily/sessions`

Purpose: Create a player-specific timed session for the published UTC daily challenge using separate non-reserving logic from unlimited mode.

Headers: `Authorization: Bearer <token>` (account JWT or anonymous `player_credential`); `Idempotency-Key` UUID.

Request: `{date?: "YYYY-MM-DD"}` (omitted `date` defaults to current UTC date).

`201` response: `{session_id, mode:"daily", puzzle_date, daily_puzzle_id, status:"active", position:1, total_questions:7, score:0, score_version, server_time, deadline_at, current_question:{question_id,revision,prompt,category,position}}`. No answer data.

Rules:
- Resolves the authenticated `player_id` from `Authorization`.
- Retrieves the `published` UTC `daily_puzzles` row (`404 DAILY_CHALLENGE_UNAVAILABLE` if none; never creates a personalized substitute).
- Creates a player-specific `game_sessions` row referencing `daily_puzzle_id` and pinning `daily_puzzles.score_version_id`. A player may create multiple independent sessions for the same daily puzzle; each appears separately in `GET /api/v1/history`.
- Creates seven `session_questions` rows pinning each `(question_id, question_revision)` from `puzzle_questions`: position 1 `active` with `started_at` and `deadline_at` (`now_ts + 30s`) computed from a single sampled `clock_timestamp()`; positions 2–7 `pending` with `started_at: null`, `deadline_at: null`.
- Atomically claims `(player_id, 'daily_session_create', idempotency_key)` in `idempotency_records` before executing in the same transaction: concurrent identical requests wait and replay the saved `201` response; different payloads return `409 IDEMPOTENCY_KEY_REUSED`; expired keys past `IDEMPOTENCY_TTL` (including pruned permanent tombstones) return `409 IDEMPOTENCY_KEY_EXPIRED` without ever re-executing.
- Never creates `question_reservations` and never acquires the unlimited advisory lock.
Errors: `400 INVALID_DATE`; `401 AUTH_REQUIRED`; `404 DAILY_CHALLENGE_UNAVAILABLE`; `409 IDEMPOTENCY_KEY_REUSED`; `409 IDEMPOTENCY_KEY_EXPIRED`; `429 RATE_LIMITED`; `503 SERVICE_UNAVAILABLE`.

## Retrieve current question
`GET /api/v1/sessions/{session_id}/current`

Purpose: Resume a session without extending deadlines or starting future timers.

Auth: session owner only (`player_id` match).

`200` response: `{session_id, mode, status, position, total_questions, score, server_time, current_question?, question_state?, deadline_at?, retry_allowed, completed_at?, final_score?, score_version?, outcomes?}`.

Rules: Reloads and repeated `GET` requests never modify `started_at` or `deadline_at`. If the `active` question has `clock_timestamp() >= deadline_at` (evaluated using post-lock wall-clock time rather than transaction-start `now()`), the backend atomically transitions it to `timed_out` (0 points). If that expired question was position 7, the session automatically completes and returns `status: "completed"`, `completed_at`, `final_score`, `score_version`, and `outcomes` without `current_question`. Never returns answer keys or aliases. `404 SESSION_NOT_FOUND` uses a non-enumerating response for missing or unowned sessions.

## Submit an answer
`POST /api/v1/sessions/{session_id}/questions/{position}/submissions`

Headers: `Authorization: Bearer <token>`; `Idempotency-Key` UUID (must be unique per individual submission attempt).

Request: `{answer:string, client_metadata?:object}`. Never accepts score, tier, match ID, completion status, or client timestamp.

`200` response: `{submission_id, outcome:"incorrect"|"correct"|"late", retry_allowed, score_awarded, score_total, question_state, deadline_at, server_time, message, status:"active"|"completed", completed_at?, final_score?, score_version?, outcomes?}`.

Normalization and validation rules: Validate UTF-8, apply Unicode NFKC normalization, trim leading/trailing whitespace, collapse repeated internal whitespace, and perform case-insensitive comparison against canonical answers, approved aliases, and explicitly configured formatting/spelling variants only (no fuzzy/semantic matching; no aggressive punctuation/accent removal). Minimum length: `1` character after trimming (`422 ANSWER_REQUIRED`). Maximum length: `200` Unicode code points (`413 ANSWER_TOO_LONG`).

Concurrency and idempotency rules (executed under deterministic row locks: `game_sessions FOR UPDATE`, then `session_questions FOR UPDATE`, using `clock_timestamp()` after lock acquisition—never transaction-start `now()`, which would remain stale across lock waits):
1. **Repeated identical request (same `Idempotency-Key` + same payload hash):** Checked first under lock via `submissions (session_question_id, idempotency_key)`. Replays the stored `response_snapshot` (`200`) without re-evaluating deadlines or double-awarding.
2. **Idempotency key reuse with different payload:** Returns `409 IDEMPOTENCY_KEY_REUSED` without mutating state. Because idempotency applies per individual request (`(session_question_id, idempotency_key)`), clients send a fresh `Idempotency-Key` for each retry after an incorrect answer.
3. **Two simultaneous correct submissions (distinct keys):** First request commits `outcome: "correct"`, awards points from the pinned `score_version`, marks `winning_submission_id`, and resolves the position. Second request observes `question_state = "correct"` and returns `409 QUESTION_ALREADY_RESOLVED` (or `409 SESSION_NOT_ACTIVE` if position 7 auto-completed). Partial unique index and composite FK prevent double awards.
4. **Two simultaneous incorrect submissions (distinct keys):** Each serializes on the lock, validates independently while `clock_timestamp() < deadline_at`, records its own `incorrect` submission with `0` points, leaves the question `active` without modifying `deadline_at`, and returns `retry_allowed: true`.
5. **Correct submission arriving alongside a timeout:** Deadline check (`clock_timestamp() >= deadline_at`) runs *before* answer matching. If `clock_timestamp() < deadline_at` under the lock, the correct answer wins and awards points. If `clock_timestamp() >= deadline_at` (or a background timeout sweeper already marked the current unadvanced question `timed_out`), the submission records `outcome: "late"`, `points_awarded: 0`, `retry_allowed: false`, and ensures `question_state: "timed_out"`.

Automatic completion: When `position == 7` reaches a terminal outcome (`correct` or `late`/`timed_out`), the server completes `game_sessions` in the same transaction (`status: "completed"`, `completed_at`, `final_score`, `score_version`, `outcomes`).

Errors: `401 AUTH_REQUIRED`; `404 SESSION_NOT_FOUND`; `409 SESSION_NOT_ACTIVE`, `WRONG_QUESTION_POSITION`, or `QUESTION_ALREADY_RESOLVED`; `409 IDEMPOTENCY_KEY_REUSED`; `413 ANSWER_TOO_LONG`; `422 ANSWER_REQUIRED`; `429 RATE_LIMITED`.

## Advance
`POST /api/v1/sessions/{session_id}/advance`

Headers: `Authorization: Bearer <token>`; `Idempotency-Key` UUID.

Request: `{expected_position?:integer}`. Never accepts score or client time.

Purpose: After a terminal outcome (`correct` or `timed_out`) on positions `1..6`, activate the next `pending` question and start its 30-second timer (`started_at = now_ts`, `deadline_at = now_ts + 30s` from a single sampled `clock_timestamp()`). If the current `active` question has `clock_timestamp() >= deadline_at` after lock acquisition, the server resolves it as a zero-point timeout first; if it was position 7, the server automatically completes the session and returns the final completed result.

`200` response: `{session_id, status:"active"|"completed", position, total_questions:7, score, server_time, current_question?, deadline_at?, completed_at?, final_score?, score_version?, outcomes?}`. Atomically claims `(player_id, 'session_advance', idempotency_key)` in `idempotency_records` before executing in the same transaction: concurrent identical requests wait and replay the stored transition; different payload with the same key returns `409 IDEMPOTENCY_KEY_REUSED`; expired keys past `IDEMPOTENCY_TTL` (including pruned permanent tombstones) return `409 IDEMPOTENCY_KEY_EXPIRED` without ever re-executing. `409 POSITION_CONFLICT` or `409 SESSION_NOT_READY` if the current position is still `active` before its deadline.

## Automatic completion (no `/complete` endpoint)
Sessions complete automatically in the same transaction whenever question 7 reaches a terminal state (`correct` or `timed_out`), whether via `POST /submissions`, `POST /advance`, `GET /current`, or the background timeout sweeper. No separate client-triggered `POST /complete` endpoint exists.

Completed responses across `GET /current`, `POST /submissions`, and `POST /advance` return the consistent completion structure:
`{session_id, status: "completed", completed_at, final_score, score_version, outcomes}`
where `outcomes` contains seven ordered entries `[{position, outcome, score_awarded, score_total}]` using only terminal public outcomes (`"correct" | "timed_out"`). Never expose canonical answers or aliases.

## History
`GET /api/v1/history?mode={unlimited|daily}&cursor={opaque}&limit={1..50}`

Auth: owner credential (`player_id` from JWT or anonymous `player_credential`).

`200` response: `{items:[{session_id,mode,status,started_at,completed_at,final_score,question_count,puzzle_date?}],next_cursor}`. Default limit 20, maximum 50. Return summaries only; no canonical answers or aliases. `400 INVALID_CURSOR` or `INVALID_MODE`; `401 AUTH_REQUIRED`; `429 RATE_LIMITED`.

## Daily challenge
`GET /api/v1/daily?date={YYYY-MM-DD}`

Purpose: Read the shared puzzle for a UTC date. Omitted date means current UTC date. Reading the daily challenge returns all seven public prompts and never creates a session or starts a timer; use `POST /api/v1/daily/sessions` to start a timed player session.

Auth: public read.

`200` response: `{puzzle_date,status:"published",rules_version,total_questions:7,timer_seconds:30,items:[{position,question_id,revision,prompt,category}],score_version_label?}`. Same date returns the same ordered public questions for every player. Never return keys, aliases, rarity mappings, or hidden metadata. `400 INVALID_DATE`; `404 DAILY_CHALLENGE_UNAVAILABLE`; `429 RATE_LIMITED`.

## Common error codes

| HTTP | Code | Meaning |
|---:|---|---|
| 400 | INVALID_REQUEST | Malformed JSON or field format |
| 400 | INVALID_DATE | Malformed UTC date parameter |
| 401 | AUTH_REQUIRED | Missing/invalid player credential |
| 403 | FORBIDDEN | Caller cannot access the resource |
| 404 | SESSION_NOT_FOUND | Missing or invisible session |
| 404 | DAILY_CHALLENGE_UNAVAILABLE | No published daily puzzle for the UTC date |
| 409 | QUESTION_POOL_EXHAUSTED | Fewer than seven eligible unlimited questions; no launch committed |
| 409 | IDEMPOTENCY_KEY_REUSED | Key used for a different request payload |
| 409 | IDEMPOTENCY_KEY_EXPIRED | Key has passed `IDEMPOTENCY_TTL` (retained as permanent tombstone; replay disabled, re-execution blocked) |
| 409 | POSITION_CONFLICT | Client's expected position is stale |
| 409 | WRONG_QUESTION_POSITION | Submitted position is not the active/current position |
| 409 | QUESTION_ALREADY_RESOLVED | Question already won or resolved; concurrent winner blocked |
| 409 | SESSION_NOT_ACTIVE | Session is already completed or abandoned |
| 409 | SESSION_NOT_READY | Current question is still active before its deadline |
| 413 | ANSWER_TOO_LONG | Input exceeds configured limit |
| 422 | ANSWER_REQUIRED | Empty or invalid input (under 1 character after trimming) |
| 422 | UNSUPPORTED_LOCALE | Requested locale is not supported |
| 429 | RATE_LIMITED | Request quota exceeded |
| 500 | INTERNAL_ERROR | Unexpected failure; include request_id only |
| 503 | SERVICE_UNAVAILABLE | Retryable failure; no partial allocation or duplicate award |

## Unresolved API choices
How much prompt detail `GET /api/v1/history` exposes in summaries; exact per-route rate-limit thresholds (`429 RATE_LIMITED`); and whether frontend/API use one origin or separate subdomains (CORS/cookie vs Bearer topology).


