import { describe, expect, it, vi } from 'vitest';
import type { Pool, PoolClient } from 'pg';
import { withTransaction } from '../../src/db/transaction.js';

function makeMockPool(queryImpl: (sql: string) => Promise<unknown>) {
  const client = {
    query: vi.fn(queryImpl),
    release: vi.fn()
  } as unknown as PoolClient;

  const pool = {
    connect: vi.fn(async () => client)
  } as unknown as Pick<Pool, 'connect'>;

  return { pool, client };
}

describe('withTransaction', () => {
  it('commits and releases client on success', async () => {
    const { pool, client } = makeMockPool(async () => ({ rows: [] }));

    const result = await withTransaction(pool, async (tx) => {
      await tx.query('SELECT 1');
      return 42;
    });

    expect(result).toBe(42);
    expect(client.query).toHaveBeenNthCalledWith(1, 'BEGIN');
    expect(client.query).toHaveBeenNthCalledWith(2, 'SELECT 1');
    expect(client.query).toHaveBeenNthCalledWith(3, 'COMMIT');
    expect(client.release).toHaveBeenCalledTimes(1);
  });

  it('rolls back, preserves original error, and releases client on failure', async () => {
    const { pool, client } = makeMockPool(async () => ({ rows: [] }));
    const originalError = new Error('domain failure');

    await expect(
      withTransaction(pool, async () => {
        throw originalError;
      })
    ).rejects.toBe(originalError);

    expect(client.query).toHaveBeenNthCalledWith(1, 'BEGIN');
    expect(client.query).toHaveBeenNthCalledWith(2, 'ROLLBACK');
    expect(client.release).toHaveBeenCalledTimes(1);
  });

  it('handles ROLLBACK failure without hiding the original error and releases client', async () => {
    const originalError = new Error('primary failure');
    const logger = { error: vi.fn() };
    const { pool, client } = makeMockPool(async (sql) => {
      if (sql === 'ROLLBACK') {
        throw new Error('connection dropped during rollback');
      }
      return { rows: [] };
    });

    await expect(
      withTransaction(
        pool,
        async () => {
          throw originalError;
        },
        logger
      )
    ).rejects.toBe(originalError);

    expect(logger.error).toHaveBeenCalledTimes(1);
    expect(client.release).toHaveBeenCalledTimes(1);
  });
});
