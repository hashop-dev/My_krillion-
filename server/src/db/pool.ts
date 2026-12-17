import { Pool, type PoolConfig } from 'pg';
import type { Logger } from 'pino';
import type { AppEnv } from '../config/env.js';

export function createDbPool(
  env: Pick<AppEnv, 'DATABASE_URL' | 'DB_POOL_MAX' | 'DB_IDLE_TIMEOUT_MS' | 'DB_CONNECTION_TIMEOUT_MS'>,
  logger: Logger
): Pool {
  const config: PoolConfig = {
    connectionString: env.DATABASE_URL,
    max: env.DB_POOL_MAX,
    idleTimeoutMillis: env.DB_IDLE_TIMEOUT_MS,
    connectionTimeoutMillis: env.DB_CONNECTION_TIMEOUT_MS
  };

  const pool = new Pool(config);

  pool.on('error', (err) => {
    logger.error({ err: { message: err.message, name: err.name } }, 'Unexpected PostgreSQL pool error');
  });

  return pool;
}

export async function checkDatabaseHealth(pool: Pool): Promise<void> {
  await pool.query('SELECT 1 AS ok');
}

export async function closeDbPool(pool: Pool): Promise<void> {
  await pool.end();
}
