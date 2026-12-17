import type { Pool, PoolClient } from 'pg';

export interface TransactionLogger {
  error(obj: Record<string, unknown>, msg: string): void;
}

/**
 * Executes a callback inside an explicit PostgreSQL transaction (`BEGIN` / `COMMIT` / `ROLLBACK`).
 * Always releases the client and preserves the original error if rollback also fails.
 */
export async function withTransaction<T>(
  pool: Pick<Pool, 'connect'>,
  callback: (client: PoolClient) => Promise<T>,
  logger?: TransactionLogger
): Promise<T> {
  const client = await pool.connect();

  try {
    await client.query('BEGIN');
    const result = await callback(client);
    await client.query('COMMIT');
    return result;
  } catch (err) {
    try {
      await client.query('ROLLBACK');
    } catch (rollbackErr) {
      logger?.error(
        {
          rollbackError: rollbackErr instanceof Error ? rollbackErr.message : String(rollbackErr)
        },
        'PostgreSQL transaction ROLLBACK failed'
      );
    }
    throw err;
  } finally {
    client.release();
  }
}

export async function acquireTransactionAdvisoryLock(
  client: PoolClient,
  lockKey: string | number
): Promise<void> {
  await client.query('SELECT pg_advisory_xact_lock($1::bigint)', [String(lockKey)]);
}
