import type { Pool } from 'pg';
import { pruneExpiredIdempotencySnapshots } from '../repositories/sweeper.repo.js';

export interface IdempotencyPruneResult {
  prunedSnapshots: number;
}

/**
 * Invokes PostgreSQL's prune_expired_idempotency_snapshots(batch_size) function
 * to null out expired response snapshots while permanently preserving tombstones.
 */
export async function runIdempotencyPrune(
  pool: Pool,
  batchSize = 500
): Promise<IdempotencyPruneResult> {
  const prunedSnapshots = await pruneExpiredIdempotencySnapshots(pool, batchSize);
  return { prunedSnapshots };
}
