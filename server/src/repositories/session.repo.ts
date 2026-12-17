import type { PoolClient } from 'pg';

export interface LockedGameSessionRow {
  session_id: string;
  player_id: string;
  mode: 'unlimited' | 'daily';
  daily_puzzle_id: string | null;
  score_version_id: string;
  status: 'active' | 'completed' | 'abandoned';
  started_at: Date;
  completed_at: Date | null;
  total_score: number;
}

export interface LockedSessionQuestionRow {
  session_question_id: string;
  session_id: string;
  mode: 'unlimited' | 'daily';
  daily_puzzle_id: string | null;
  position: number;
  question_id: string;
  question_revision: number;
  started_at: Date | null;
  deadline_at: Date | null;
  resolved_at: Date | null;
  state: 'pending' | 'active' | 'correct' | 'timed_out';
  score_awarded: number;
  winning_submission_id: string | null;
  prompt: string;
  category: string;
  locale: string;
}

export async function lockSessionForUpdate(
  client: PoolClient,
  sessionId: string
): Promise<LockedGameSessionRow | null> {
  const result = await client.query<LockedGameSessionRow>(
    `SELECT
       session_id,
       player_id,
       mode,
       daily_puzzle_id,
       score_version_id,
       status,
       started_at,
       completed_at,
       total_score
     FROM public.game_sessions
     WHERE session_id = $1
     FOR UPDATE`,
    [sessionId]
  );

  return result.rows[0] ?? null;
}

export async function lockSessionQuestionsForUpdate(
  client: PoolClient,
  sessionId: string
): Promise<LockedSessionQuestionRow[]> {
  const result = await client.query<LockedSessionQuestionRow>(
    `SELECT
       sq.session_question_id,
       sq.session_id,
       sq.mode,
       sq.daily_puzzle_id,
       sq.position,
       sq.question_id,
       sq.question_revision,
       sq.started_at,
       sq.deadline_at,
       sq.resolved_at,
       sq.state,
       sq.score_awarded,
       sq.winning_submission_id,
       qr.prompt,
       qr.category,
       qr.locale
     FROM public.session_questions sq
     JOIN public.question_revisions qr
       ON qr.question_id = sq.question_id
      AND qr.revision = sq.question_revision
     WHERE sq.session_id = $1
     ORDER BY sq.position ASC
     FOR UPDATE OF sq`,
    [sessionId]
  );

  return result.rows;
}

export async function sampleDbClockTimestamp(client: PoolClient): Promise<Date> {
  const result = await client.query<{ now_ts: Date }>('SELECT clock_timestamp() AS now_ts');
  return result.rows[0]!.now_ts;
}

export async function markQuestionTimedOut(
  client: PoolClient,
  params: { sessionQuestionId: string; resolvedAt: Date }
): Promise<void> {
  await client.query(
    `UPDATE public.session_questions
     SET state = 'timed_out',
         resolved_at = $2,
         score_awarded = 0
     WHERE session_question_id = $1
       AND state = 'active'`,
    [params.sessionQuestionId, params.resolvedAt]
  );
}

export async function markQuestionCorrect(
  client: PoolClient,
  params: {
    sessionQuestionId: string;
    resolvedAt: Date;
    scoreAwarded: number;
    winningSubmissionId: string;
  }
): Promise<void> {
  await client.query(
    `UPDATE public.session_questions
     SET state = 'correct',
         resolved_at = $2,
         score_awarded = $3,
         winning_submission_id = $4
     WHERE session_question_id = $1
       AND state = 'active'`,
    [params.sessionQuestionId, params.resolvedAt, params.scoreAwarded, params.winningSubmissionId]
  );
}

export async function updateSessionTotalScore(
  client: PoolClient,
  params: { sessionId: string; totalScore: number }
): Promise<void> {
  await client.query(
    `UPDATE public.game_sessions
     SET total_score = $2
     WHERE session_id = $1`,
    [params.sessionId, params.totalScore]
  );
}

export async function markSessionCompleted(
  client: PoolClient,
  params: { sessionId: string; completedAt: Date; finalScore: number }
): Promise<void> {
  await client.query(
    `UPDATE public.game_sessions
     SET status = 'completed',
         completed_at = $2,
         total_score = $3
     WHERE session_id = $1`,
    [params.sessionId, params.completedAt, params.finalScore]
  );
}

export async function markUnlimitedReservationsConsumed(
  client: PoolClient,
  sessionId: string
): Promise<void> {
  await client.query(
    `UPDATE public.question_reservations
     SET reservation_status = 'consumed'
     WHERE session_id = $1
       AND reservation_status = 'reserved'`,
    [sessionId]
  );
}

export async function findScoreVersionNumber(
  client: PoolClient,
  scoreVersionId: string
): Promise<number> {
  const result = await client.query<{ version_number: number }>(
    `SELECT version_number
     FROM public.score_versions
     WHERE score_version_id = $1`,
    [scoreVersionId]
  );
  const row = result.rows[0];
  if (!row) {
    throw new Error(`Score version ${scoreVersionId} not found`);
  }
  return row.version_number;
}

export async function activatePendingSessionQuestion(
  client: PoolClient,
  sessionQuestionId: string
): Promise<{ started_at: Date; deadline_at: Date }> {
  const result = await client.query<{ started_at: Date; deadline_at: Date }>(
    `WITH ts AS (
       SELECT clock_timestamp() AS now_ts
     )
     UPDATE public.session_questions sq
     SET state = 'active',
         started_at = ts.now_ts,
         deadline_at = ts.now_ts + interval '30 seconds'
     FROM ts
     WHERE sq.session_question_id = $1
       AND sq.state = 'pending'
     RETURNING sq.started_at, sq.deadline_at`,
    [sessionQuestionId]
  );

  const row = result.rows[0];
  if (!row) {
    throw new Error(`Failed to activate session_question ${sessionQuestionId}`);
  }
  return row;
}
