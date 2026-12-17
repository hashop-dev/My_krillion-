import type { Pool, PoolClient } from 'pg';

export interface PublishedDailyPuzzleRow {
  daily_puzzle_id: string;
  puzzle_date: string;
  status: string;
  rules_version: string;
  score_version_id: string;
  score_version_number: number;
}

export interface DailyPublicQuestionRow {
  position: number;
  question_id: string;
  revision: number;
  prompt: string;
  category: string;
}

export interface CreatedDailySessionRow {
  session_id: string;
  server_time: Date;
  deadline_at: Date;
  question_id: string;
  revision: number;
  prompt: string;
  category: string;
  position: number;
}

type Queryable = Pool | PoolClient;

export async function findPublishedDailyPuzzleByDate(
  db: Queryable,
  utcDate: string | null
): Promise<PublishedDailyPuzzleRow | null> {
  const result = await db.query<PublishedDailyPuzzleRow>(
    `SELECT
       dp.daily_puzzle_id,
       to_char(dp.puzzle_date, 'YYYY-MM-DD') AS puzzle_date,
       dp.status,
       dp.rules_version,
       dp.score_version_id,
       sv.version_number AS score_version_number
     FROM public.daily_puzzles dp
     JOIN public.score_versions sv
       ON sv.score_version_id = dp.score_version_id
     WHERE dp.puzzle_date = COALESCE($1::date, (clock_timestamp() AT TIME ZONE 'UTC')::date)
       AND dp.status = 'published'`,
    [utcDate]
  );

  return result.rows[0] ?? null;
}

export async function findPublishedDailyQuestions(
  db: Queryable,
  dailyPuzzleId: string
): Promise<DailyPublicQuestionRow[]> {
  const result = await db.query<DailyPublicQuestionRow>(
    `SELECT
       pq.position,
       pq.question_id,
       pq.question_revision AS revision,
       qr.prompt,
       qr.category
     FROM public.puzzle_questions pq
     JOIN public.question_revisions qr
       ON qr.question_id = pq.question_id
      AND qr.revision = pq.question_revision
     WHERE pq.daily_puzzle_id = $1
     ORDER BY pq.position ASC`,
    [dailyPuzzleId]
  );

  return result.rows;
}

/**
 * Atomically creates a daily game_sessions row and all 7 session_questions rows
 * (position 1 active with a single-sampled clock_timestamp() 30s timer;
 * positions 2..7 pending with NULL timers). Never touches question_reservations.
 */
export async function insertDailySessionAndQuestions(
  client: PoolClient,
  params: {
    playerId: string;
    dailyPuzzleId: string;
    scoreVersionId: string;
  }
): Promise<CreatedDailySessionRow> {
  const result = await client.query<CreatedDailySessionRow>(
    `WITH ts AS (
       SELECT clock_timestamp() AS now_ts
     ),
     ins_session AS (
       INSERT INTO public.game_sessions (
         player_id, mode, daily_puzzle_id, score_version_id, status, started_at, total_score
       )
       SELECT $1, 'daily', $2, $3, 'active', ts.now_ts, 0
       FROM ts
       RETURNING session_id, started_at
     ),
     ins_questions AS (
       INSERT INTO public.session_questions (
         session_id,
         mode,
         daily_puzzle_id,
         position,
         question_id,
         question_revision,
         started_at,
         deadline_at,
         state,
         score_awarded
       )
       SELECT
         ins_session.session_id,
         'daily',
         $2,
         pq.position,
         pq.question_id,
         pq.question_revision,
         CASE WHEN pq.position = 1 THEN ts.now_ts ELSE NULL END,
         CASE WHEN pq.position = 1 THEN ts.now_ts + interval '30 seconds' ELSE NULL END,
         CASE WHEN pq.position = 1 THEN 'active' ELSE 'pending' END,
         0
       FROM ins_session
       CROSS JOIN ts
       JOIN public.puzzle_questions pq
         ON pq.daily_puzzle_id = $2
       ORDER BY pq.position ASC
       RETURNING session_id, position, question_id, question_revision, started_at, deadline_at
     )
     SELECT
       iq.session_id,
       iq.started_at AS server_time,
       iq.deadline_at,
       iq.question_id,
       iq.question_revision AS revision,
       qr.prompt,
       qr.category,
       iq.position
     FROM ins_questions iq
     JOIN public.question_revisions qr
       ON qr.question_id = iq.question_id
      AND qr.revision = iq.question_revision
     WHERE iq.position = 1`,
    [params.playerId, params.dailyPuzzleId, params.scoreVersionId]
  );

  const row = result.rows[0];
  if (!row) {
    throw new Error('Failed to create daily session questions');
  }
  return row;
}
