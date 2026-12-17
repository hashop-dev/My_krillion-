import 'dotenv/config';
import request from 'supertest';
import { afterAll, beforeAll, describe, expect, it } from 'vitest';
import type { Pool } from 'pg';
import { parseEnv, type AppEnv } from '../../src/config/env.js';
import { createLogger } from '../../src/logging/logger.js';
import { closeDbPool, createDbPool } from '../../src/db/pool.js';
import { withTransaction } from '../../src/db/transaction.js';
import { createApp } from '../../src/app.js';

const hasDbUrl = Boolean(process.env.DATABASE_URL);

describe.skipIf(!hasDbUrl)('M3B-1 integration: local PostgreSQL (rocket_api) and health endpoints', () => {
  let pool: Pool;
  let env: AppEnv;
  const logger = createLogger({ NODE_ENV: 'test', LOG_LEVEL: 'silent' });

  beforeAll(() => {
    env = parseEnv({ ...process.env, NODE_ENV: 'test' });
    pool = createDbPool(env, logger);
  });

  afterAll(async () => {
    if (pool) {
      await closeDbPool(pool);
    }
  });

  it('connects strictly as restricted rocket_api (NOBYPASSRLS) and executes harmless SELECT', async () => {
    const roleResult = await pool.query<{ current_user: string; rolbypassrls: boolean }>(
      `SELECT current_user, r.rolbypassrls
       FROM pg_roles r
       WHERE r.rolname = current_user`
    );

    expect(roleResult.rows[0]?.current_user).toBe('rocket_api');
    expect(roleResult.rows[0]?.rolbypassrls).toBe(false);

    const qCount = await withTransaction(pool, async (client) => {
      const res = await client.query<{ cnt: string }>('SELECT count(*)::text AS cnt FROM public.questions');
      return Number(res.rows[0]?.cnt ?? '0');
    });

    expect(qCount).toBeGreaterThanOrEqual(0);
  });

  it('GET /healthz returns 200 without querying database', async () => {
    const failingPool = {
      query: async () => {
        throw new Error('DB should not be called by /healthz');
      }
    } as unknown as Pool;

    const app = createApp({ env, logger, pool: failingPool });
    const res = await request(app).get('/healthz');

    expect(res.status).toBe(200);
    expect(res.body.status).toBe('ok');
    expect(typeof res.body.timestamp).toBe('string');
  });

  it('GET /readyz returns 200 when local PostgreSQL is reachable', async () => {
    const app = createApp({ env, logger, pool });
    const res = await request(app).get('/readyz');

    expect(res.status).toBe(200);
    expect(res.body).toEqual({
      status: 'ready',
      database: 'ok'
    });
  });

  it('GET /readyz returns 503 without leaking connection details when database is unavailable', async () => {
    const unavailablePool = {
      query: async () => {
        throw new Error('connect ECONNREFUSED postgresql://rocket_api:secret@127.0.0.1:54322/postgres');
      }
    } as unknown as Pool;

    const app = createApp({ env, logger, pool: unavailablePool });
    const res = await request(app).get('/readyz');

    expect(res.status).toBe(503);
    expect(res.body.code).toBe('SERVICE_UNAVAILABLE');
    expect(res.body.message).toBe('Database is unavailable');
    expect(typeof res.body.request_id).toBe('string');
    expect(JSON.stringify(res.body)).not.toContain('secret');
    expect(JSON.stringify(res.body)).not.toContain('ECONNREFUSED');
  });

  it('returns standard 404 and 400 INVALID_REQUEST error shapes', async () => {
    const app = createApp({ env, logger, pool });

    const notFoundRes = await request(app).get('/api/v1/does-not-exist');
    expect(notFoundRes.status).toBe(404);
    expect(notFoundRes.body).toMatchObject({
      code: 'NOT_FOUND',
      message: 'Resource not found'
    });
    expect(typeof notFoundRes.body.request_id).toBe('string');

    const badJsonRes = await request(app)
      .post('/healthz')
      .set('Content-Type', 'application/json')
      .send('{"broken":');
    expect(badJsonRes.status).toBe(400);
    expect(badJsonRes.body).toMatchObject({
      code: 'INVALID_REQUEST',
      message: 'Malformed JSON request body'
    });
    expect(typeof badJsonRes.body.request_id).toBe('string');
  });
});
