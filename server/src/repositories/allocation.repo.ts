import type { PoolClient } from 'pg';

export interface ActiveScoreVersionRow {
  score_version_id: string;
  version_number: number;
}

export interface EligibleUnlimitedQuestionRow {
  question_id: string;
  question_revision: number;
  prompt: string;
  category: string;
}

export interface CreatedUnlimitedSessionRow {
  session_id: string;
  server_time: Date;
  deadline_at: Date;
  position: number;
  question_id: string;
  revision: number;
}

export async function findActiveUnlimitedScoreVersion(
  client: PoolClient
): Promise<ActiveScoreVersionRow | null> {
  const result = await client.query<ActiveScoreVersionRow>(
    `SELECT score_version_id, version_number
     FROM public.score_versions
     WHERE mode = 'unlimited'
       AND status = 'active'
     ORDER BY version_number DESC
     LIMIT 1`
  );

  return result.rows[0] ?? null;
}

export async function selectAndLockEligibleUnlimitedQuestions(
  client: PoolClient,
  params: {
    locale: string;
    scoreVersionId: string;
    limit: number;
  }
): Promise<EligibleUnlimitedQuestionRow[]> {
  const result = await client.query<EligibleUnlimitedQuestionRow>(
    `SELECT
       q.question_id,
       q.current_revision AS question_revision,
       qr.prompt,
       qr.category
     FROM public.questions q
     JOIN public.question_revisions qr
       ON qr.question_id = q.question_id
      AND qr.revision = q.current_revision
     WHERE q.status = 'approved'
       AND qr.approved_at IS NOT NULL
       AND qr.locale = $1
       AND NOT EXISTS (
         SELECT 1
         FROM public.question_reservations qres
         WHERE qres.question_id = q.question_id
       )
       AND EXISTS (
         SELECT 1
         FROM public.question_answers qa
         JOIN public.rarity_scores rs
           ON rs.mapping_id = qa.mapping_id
          AND rs.score_version_id = $2
         WHERE qa.question_id = q.question_id
           AND qa.question_revision = q.current_revision
           AND qa.approval_status = 'approved'
       )
     ORDER BY random()
     LIMIT $3`,
    [params.locale, params.scoreVersionId, params.limit]
  );

  return result.rows;
}

/**
 * Atomically creates the unlimited game_sessions row, 7 permanent question_reservations,
 * and 7 session_questions (position 1 active with a single-sampled clock_timestamp() 30s timer;
 * positions 2..7 pending with NULL timers).
 */
export async function insertUnlimitedSessionReservationsAndQuestions(
  client: PoolClient,
  params: {
    playerId: string;
    scoreVersionId: string;
    questionIds: string[];
    questionRevisions: number[];
  }
): Promise<CreatedUnlimitedSessionRow> {
  const result = await client.query<CreatedUnlimitedSessionRow>(
    `WITH ts AS (
       SELECT clock_timestamp() AS now_ts
     ),
     picked AS (
       SELECT
         u.question_id,
         u.question_revision,
         u.pos::smallint AS position
       FROM unnest($3::uuid[], $4::integer[]) WITH ORDINALITY AS u(question_id, question_revision, pos)
     ),
     ins_session AS (
       INSERT INTO public.game_sessions (
         player_id, mode, daily_puzzle_id, score_version_id, status, started_at, total_score
       )
       SELECT $1, 'unlimited', NULL, $2, 'active', ts.now_ts, 0
       FROM ts
       RETURNING session_id, started_at
     ),
     ins_reservations AS (
       INSERT INTO public.question_reservations (
         question_id, session_id, mode, question_revision, reserved_at, reservation_status
       )
       SELECT
         p.question_id,
         ins_session.session_id,
         'unlimited',
         p.question_revision,
         ts.now_ts,
         'reserved'
       FROM picked p
       CROSS JOIN ins_session
       CROSS JOIN ts
       RETURNING question_id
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
         'unlimited',
         NULL,
         p.position,
         p.question_id,
         p.question_revision,
         CASE WHEN p.position = 1 THEN ts.now_ts ELSE NULL END,
         CASE WHEN p.position = 1 THEN ts.now_ts + interval '30 seconds' ELSE NULL END,
         CASE WHEN p.position = 1 THEN 'active' ELSE 'pending' END,
         0
       FROM picked p
       CROSS JOIN ins_session
       CROSS JOIN ts
       ORDER BY p.position ASC
       RETURNING session_id, position, question_id, question_revision, started_at, deadline_at
     )
     SELECT
       iq.session_id,
       iq.started_at AS server_time,
       iq.deadline_at,
       iq.position,
       iq.question_id,
       iq.question_revision AS revision
     FROM ins_questions iq
     CROSS JOIN (SELECT count(*) AS reserved_cnt FROM ins_reservations) rc
     WHERE iq.position = 1`,
    [params.playerId, params.scoreVersionId, params.questionIds, params.questionRevisions]
  );

  const row = result.rows[0];
  if (!row) {
    throw new Error('Failed to create unlimited session');
  }
  return row;
}
