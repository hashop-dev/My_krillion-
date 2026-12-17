import type { Pool, PoolClient } from 'pg';
import type { LockedGameSessionRow } from './session.repo.js';

export async function findExpiredActiveSessionIds(
  pool: Pool,
  batchSize: number
): Promise<string[]> {
  const result = await pool.query<{ session_id: string }>(
    `SELECT DISTINCT session_id
     FROM public.session_questions
     WHERE state = 'active'
       AND deadline_at <= clock_timestamp()
     ORDER BY session_id ASC
     LIMIT $1`,
    [batchSize]
  );

  return result.rows.map((row) => row.session_id);
}

export async function lockSessionsByIdsSkipLocked(
  client: PoolClient,
  sessionIds: string[]
): Promise<LockedGameSessionRow[]> {
  if (sessionIds.length === 0) {
    return [];
  }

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
     WHERE session_id = ANY($1::uuid[])
       AND status = 'active'
     ORDER BY session_id ASC
     FOR UPDATE SKIP LOCKED`,
    [sessionIds]
  );

  return result.rows;
}

export async function findAbandonmentCandidateSessionIds(
  pool: Pool,
  abandonAfterMs: number,
  batchSize: number
): Promise<string[]> {
  const result = await pool.query<{ session_id: string }>(
    `SELECT gs.session_id
     FROM public.game_sessions gs
     WHERE gs.status = 'active'
       AND NOT EXISTS (
         SELECT 1
         FROM public.session_questions sq
         WHERE sq.session_id = gs.session_id
           AND sq.state = 'active'
       )
       AND COALESCE(
         (
           SELECT max(sq.resolved_at)
           FROM public.session_questions sq
           WHERE sq.session_id = gs.session_id
         ),
         gs.started_at
       ) <= clock_timestamp() - make_interval(secs => $1::double precision / 1000.0)
     ORDER BY gs.session_id ASC
     LIMIT $2`,
    [abandonAfterMs, batchSize]
  );

  return result.rows.map((row) => row.session_id);
}

export async function isSessionAbandonmentEligible(
  client: PoolClient,
  sessionId: string,
  abandonAfterMs: number
): Promise<boolean> {
  const result = await client.query<{ eligible: boolean }>(
    `SELECT (
       gs.status = 'active'
       AND NOT EXISTS (
         SELECT 1
         FROM public.session_questions sq
         WHERE sq.session_id = gs.session_id
           AND sq.state = 'active'
       )
       AND EXISTS (
         SELECT 1
         FROM public.session_questions sq
         WHERE sq.session_id = gs.session_id
           AND sq.state = 'pending'
       )
       AND COALESCE(
         (
           SELECT max(sq.resolved_at)
           FROM public.session_questions sq
           WHERE sq.session_id = gs.session_id
         ),
         gs.started_at
       ) <= clock_timestamp() - make_interval(secs => $2::double precision / 1000.0)
     ) AS eligible
     FROM public.game_sessions gs
     WHERE gs.session_id = $1`,
    [sessionId, abandonAfterMs]
  );

  return result.rows[0]?.eligible === true;
}

export async function markSessionAbandoned(
  client: PoolClient,
  sessionId: string
): Promise<void> {
  await client.query(
    `UPDATE public.game_sessions
     SET status = 'abandoned'
     WHERE session_id = $1
       AND status = 'active'`,
    [sessionId]
  );
}

export async function markUnlimitedReservationsAbandoned(
  client: PoolClient,
  sessionId: string
): Promise<void> {
  await client.query(
    `UPDATE public.question_reservations
     SET reservation_status = 'abandoned'
     WHERE session_id = $1
       AND reservation_status = 'reserved'`,
    [sessionId]
  );
}

export async function pruneExpiredIdempotencySnapshots(
  pool: Pool,
  batchSize: number
): Promise<number> {
  const result = await pool.query<{ pruned_count: number }>(
    `SELECT public.prune_expired_idempotency_snapshots($1::integer) AS pruned_count`,
    [batchSize]
  );

  return result.rows[0]?.pruned_count ?? 0;
}
