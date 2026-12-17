import type { Pool } from 'pg';
import type { HistoryCursor } from '../schemas/history.schema.js';

export interface HistorySessionRow {
  session_id: string;
  mode: 'unlimited' | 'daily';
  status: 'active' | 'completed' | 'abandoned';
  started_at: Date;
  completed_at: Date | null;
  total_score: number;
  question_count: number;
  puzzle_date: string | null;
}

export async function listPlayerSessionHistory(
  pool: Pool,
  params: {
    playerId: string;
    mode: 'unlimited' | 'daily' | null;
    cursor: HistoryCursor | null;
    limit: number;
  }
): Promise<HistorySessionRow[]> {
  const values: unknown[] = [params.playerId];
  const conditions: string[] = ['gs.player_id = $1'];

  if (params.mode !== null) {
    values.push(params.mode);
    conditions.push(`gs.mode = $${values.length}`);
  }

  if (params.cursor !== null) {
    values.push(params.cursor.started_at);
    const tsIdx = values.length;
    values.push(params.cursor.session_id);
    const idIdx = values.length;
    conditions.push(`(gs.started_at, gs.session_id) < ($${tsIdx}::timestamptz, $${idIdx}::uuid)`);
  }

  values.push(params.limit + 1);
  const limitIdx = values.length;

  const result = await pool.query<HistorySessionRow>(
    `SELECT
       gs.session_id,
       gs.mode,
       gs.status,
       gs.started_at,
       gs.completed_at,
       gs.total_score,
       (SELECT count(*)::int FROM public.session_questions sq WHERE sq.session_id = gs.session_id) AS question_count,
       to_char(dp.puzzle_date, 'YYYY-MM-DD') AS puzzle_date
     FROM public.game_sessions gs
     LEFT JOIN public.daily_puzzles dp
       ON dp.daily_puzzle_id = gs.daily_puzzle_id
     WHERE ${conditions.join(' AND ')}
     ORDER BY gs.started_at DESC, gs.session_id DESC
     LIMIT $${limitIdx}`,
    values
  );

  return result.rows;
}
