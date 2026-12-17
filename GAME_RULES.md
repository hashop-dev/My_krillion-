# Game Rules

## Basis

These are Rocket's approved product rules, not claims about Krillion. Phase 0 observed Krillion's seven prompts and 25-second timer; Rocket's approved timer is 30 seconds.

## Modes

### Unlimited Mode
- Each launch contains exactly seven distinct eligible questions, 30 seconds each.
- A question may be reserved to only one unlimited launch globally. Reservations are permanent, including after abandonment, timeout, or failure.
- Allocation and session creation are one atomic operation: all seven questions and the session are created, or none are. Only question 1 becomes `active` with a running timer at creation; questions 2 through 7 begin `pending` with no deadline.
- If fewer than seven eligible questions remain, do not create a session or partial reservation. Return QUESTION_POOL_EXHAUSTED with required and available counts.
- This reservation pool is separate from daily challenges.

### Daily Challenge
- One ordered set of seven questions is published per UTC date.
- Every player receives the same published questions, order, content revisions, rules, and scoring version.
- Player sessions reference the shared read-only `daily_puzzle_id`, pin the puzzle's content and scoring versions, create seven `session_questions` rows (position 1 `active`, positions 2–7 `pending`), start only question 1's timer, and never create `question_reservations`.
- Published daily sets and their scoring versions remain immutable and reproducible.

## Launch and question lifecycle
1. The player presents an authenticated account token or an anonymous player credential (initialized via `POST /api/v1/players/anonymous`) and requests a launch for Unlimited or Daily mode.
2. The server verifies the player identity, performs eligibility checks, and runs mode-specific session creation logic (atomic reservation allocation for Unlimited; read-only lookup of the published UTC puzzle for Daily).
3. The server creates an active session with all seven `session_questions`, starts only question 1's 30-second timer, leaves questions 2–7 `pending` with no deadline, and returns only public prompt data for question 1, position, server time, and deadline. Answers and aliases stay server-side.
4. The player submits free text. The server normalizes and checks canonical answers, approved aliases, and configured formatting/spelling variants.
5. An incorrect answer earns zero and may be retried while time remains. A correct answer is scored by the server and resolves the position.
6. For positions 1 through 6, once the current question is terminal (`correct` or `timed_out`), the client requests advance. If the current question is still `active` past its deadline, the server resolves it as a zero-point timeout first. The server then activates the next `pending` question and starts its 30-second timer.
7. **Automatic completion:** When the seventh question reaches a terminal outcome (`correct` or `timed_out`), the server automatically marks the session `completed` in the same transaction, calculates the authoritative cumulative score, records `completed_at`, and returns the final result. No separate client-triggered completion request is required.

Only the server may change session or question state.

## Timer
- All seven questions are created at launch, but only the current `active` question has a running 30-second deadline (`started_at` and `deadline_at`). Future `pending` questions have no active deadline (`NULL`) until the backend activates them.
- Question 1's timer starts when the session is created. Each subsequent question's timer (positions 2–7) starts only when the backend transitions that question from `pending` to `active` during advance.
- Store start and deadline timestamps in PostgreSQL. Client countdowns are display-only.
- Reloads, retries, and repeated `GET` requests never extend active deadlines or start future timers. Use authoritative PostgreSQL wall-clock time (`clock_timestamp()`) after lock acquisition—never transaction-start `now()`, which freezes before lock waits—to activate timers and decide whether a submission is late. When activating a question (unlimited launch, daily launch, or advance), derive `started_at` and `deadline_at` (`started_at + 30s`) from a single sampled `clock_timestamp()`.
- A timed-out question receives exactly one zero-point outcome.
- **Resolving expired questions without another client request:**
  - **Lazy resolution:** Any subsequent session request (`GET /current`, `POST /submissions`, `POST /advance`) that observes an `active` question with `clock_timestamp() >= deadline_at` after acquiring locks atomically transitions it to `timed_out` with 0 points before proceeding (and auto-completes the session if it is position 7).
  - **Background timeout sweep:** If the player never sends another request, a periodic background sweeper finds `active` questions with `deadline_at <= clock_timestamp()`, locks `game_sessions` before `session_questions` in deterministic order (`SKIP LOCKED`), rechecks state and `deadline_at <= clock_timestamp()`, and transitions expired rows to `timed_out` (`score_awarded = 0`, `resolved_at = clock_timestamp()`). If position 7 times out during a sweep, the sweeper automatically marks the session `completed`, records `completed_at = clock_timestamp()`, and finalizes `total_score`.
  - **Inactivity abandonment:** If a question in positions 1–6 times out and the player never requests advance, remaining `pending` questions never start their timers. After a configured inactivity retention period, a background abandonment sweeper marks the session `abandoned` (and updates unlimited `question_reservations` audit status to `abandoned`) without releasing reservations.

## Submission and scoring
- Keep answer validation separate from rarity classification.
- Do not accept unsupported semantic guesses solely because they are similar.
- Submission outcomes are strictly `incorrect`, `correct`, or `late`. Unsupported or unmatched guesses resolve as `incorrect` and remain retryable while the deadline is active.
- On correct match, apply the points configured for that question-answer mapping in the session's pinned score version.
- Never accept score, tier, matched entity, client time, or completion status from the client.
- Each individual submission request uses its own `Idempotency-Key`. Same key and same payload returns the saved result; same key with a different payload returns a conflict. Retrying with a new incorrect or corrected answer uses a fresh `Idempotency-Key` and is never blocked while the deadline is active.
- A correct answer or timeout is terminal for that position. Concurrent submissions cannot award more than once.
- Incorrect attempts remain retryable before deadline; do not silently rewrite a player's answer. Any correction preview must be shown before scoring.
- Final score is the sum of seven server-recorded terminal scores.

## Edge cases
- **Pool exhausted:** HTTP 409 QUESTION_POOL_EXHAUSTED; no launch, session, or reservations are committed.
- **Concurrent launches:** serialize unlimited allocation with a transaction-scoped advisory lock; the `question_reservations` primary key is the final uniqueness guard.
- **Abandoned launch:** mark session `abandoned` (and unlimited reservation audit status `abandoned`) after a configured inactivity retention period without starting `pending` timers or releasing reservations.
- **Late answer:** resolve timeout for zero; no retry.
- **Duplicate request:** atomically claim the `Idempotency-Key` before executing; concurrent identical requests wait and return the stored response (never executing or awarding twice), and expired keys past `IDEMPOTENCY_TTL` are retained as permanent tombstones (with large response snapshots pruned) that return `409 IDEMPOTENCY_KEY_EXPIRED` (or `409 IDEMPOTENCY_KEY_REUSED` on payload mismatch) rather than ever re-executing.
- **Two simultaneous correct answers:** lock the session-question row; commit at most one winning submission.
- **Clock mismatch:** ignore client clock and return server_time/deadline_at.
- **Missing daily set:** return DAILY_CHALLENGE_UNAVAILABLE; never create a personalized substitute.
- **Content or scoring update:** create a new immutable revision; existing sessions and historical challenges keep their pinned versions.
- **Database failure:** roll back allocation or score transaction completely.

## Research integrity

Phase 0 confirmed visible Krillion timing, scoring feedback, and a server-facing submit route only. It did not establish Krillion's allocation rules, timer enforcement, or proprietary scoring algorithm.
