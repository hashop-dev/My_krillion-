import type { Pool } from 'pg';
import { listPlayerSessionHistory } from '../repositories/history.repo.js';
import { encodeHistoryCursor, type HistoryCursor } from '../schemas/history.schema.js';

export interface HistorySummaryItem {
  session_id: string;
  mode: 'unlimited' | 'daily';
  status: 'active' | 'completed' | 'abandoned';
  started_at: string;
  completed_at: string | null;
  final_score: number;
  question_count: number;
  puzzle_date?: string;
}

export interface HistoryResponse {
  items: HistorySummaryItem[];
  next_cursor: string | null;
}

export async function getPlayerHistory(params: {
  pool: Pool;
  playerId: string;
  mode: 'unlimited' | 'daily' | null;
  cursor: HistoryCursor | null;
  limit: number;
}): Promise<HistoryResponse> {
  const rows = await listPlayerSessionHistory(params.pool, {
    playerId: params.playerId,
    mode: params.mode,
    cursor: params.cursor,
    limit: params.limit
  });

  const hasMore = rows.length > params.limit;
  const pageRows = hasMore ? rows.slice(0, params.limit) : rows;
  const lastRow = pageRows[pageRows.length - 1];

  const items: HistorySummaryItem[] = pageRows.map((row) => ({
    session_id: row.session_id,
    mode: row.mode,
    status: row.status,
    started_at: row.started_at.toISOString(),
    completed_at: row.completed_at ? row.completed_at.toISOString() : null,
    final_score: row.total_score,
    question_count: row.question_count,
    ...(row.puzzle_date ? { puzzle_date: row.puzzle_date } : {})
  }));

  return {
    items,
    next_cursor:
      hasMore && lastRow
        ? encodeHistoryCursor({
            started_at: lastRow.started_at.toISOString(),
            session_id: lastRow.session_id
          })
        : null
  };
}
