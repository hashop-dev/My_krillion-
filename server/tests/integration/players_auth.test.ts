import 'dotenv/config';
import { execFileSync } from 'node:child_process';
import express from 'express';
import request from 'supertest';
import { afterAll, beforeAll, describe, expect, it } from 'vitest';
import type { Pool } from 'pg';
import { parseEnv, type AppEnv } from '../../src/config/env.js';
import { createLogger } from '../../src/logging/logger.js';
import { closeDbPool, createDbPool } from '../../src/db/pool.js';
import { createApp } from '../../src/app.js';
import { createAuthMiddleware } from '../../src/middleware/auth.js';
import { createErrorHandler } from '../../src/middleware/errorHandler.js';
import { requestContext } from '../../src/middleware/requestContext.js';
import { hashCredential } from '../../src/services/identity.service.js';

const hasDbUrl = Boolean(process.env.DATABASE_URL && process.env.CREDENTIAL_HMAC_PEPPER);

function runAdminSql(sql: string): void {
  execFileSync(
    'docker',
    ['exec', '-i', 'supabase_db_rocket', 'psql', '-U', 'supabase_admin', '-d', 'postgres', '-v', 'ON_ERROR_STOP=1'],
    { input: sql, stdio: ['pipe', 'pipe', 'pipe'] }
  );
}

describe.skipIf(!hasDbUrl)('M3B-2 integration: anonymous players, auth middleware, and rate limiting', () => {
  let pool: Pool;
  let env: AppEnv;
  const logger = createLogger({ NODE_ENV: 'test', LOG_LEVEL: 'silent' });
  const createdPlayerIds: string[] = [];

  beforeAll(() => {
    env = parseEnv({
      ...process.env,
      NODE_ENV: 'test',
      ANONYMOUS_PLAYER_RATE_LIMIT_MAX: '50'
    });
    pool = createDbPool(env, logger);
  });

  afterAll(async () => {
    if (pool) {
      await closeDbPool(pool);
    }
    if (createdPlayerIds.length > 0) {
      const idList = createdPlayerIds.map((id) => `'${id}'`).join(',');
      runAdminSql(
        `DELETE FROM public.player_credentials WHERE player_id IN (${idList});
         DELETE FROM public.players WHERE player_id IN (${idList});`
      );
    }
  });

  it('POST /api/v1/players/anonymous creates player + hashed credential and never stores plaintext', async () => {
    const app = createApp({ env, logger, pool });

    const res = await request(app).post('/api/v1/players/anonymous').send({ privacy_version: 'v1' });

    expect(res.status).toBe(201);
    expect(typeof res.body.player_id).toBe('string');
    expect(res.body.player_credential).toMatch(/^rk_anon_[A-Za-z0-9_-]{43}$/);
    expect(res.body.privacy_version).toBe('v1');
    expect(typeof res.body.created_at).toBe('string');

    createdPlayerIds.push(res.body.player_id);

    const dbRes = await pool.query<{ credential_hash: string; status: string }>(
      `SELECT credential_hash, status
       FROM public.player_credentials
       WHERE player_id = $1`,
      [res.body.player_id]
    );

    expect(dbRes.rows).toHaveLength(1);
    const storedHash = dbRes.rows[0]?.credential_hash ?? '';
    expect(storedHash).not.toBe(res.body.player_credential);
    expect(storedHash).toBe(hashCredential(res.body.player_credential, env.CREDENTIAL_HMAC_PEPPER!));
    expect(dbRes.rows[0]?.status).toBe('active');
  });

  it('POST /api/v1/players/anonymous rejects unknown fields with 400 INVALID_REQUEST', async () => {
    const app = createApp({ env, logger, pool });
    const res = await request(app)
      .post('/api/v1/players/anonymous')
      .send({ player_id: '11111111-1111-1111-1111-111111111111' });

    expect(res.status).toBe(400);
    expect(res.body.code).toBe('INVALID_REQUEST');
  });

  it('authenticates valid Bearer credentials and rejects missing/malformed/invalid/revoked/expired/suspended', async () => {
    const app = createApp({ env, logger, pool });
    const pepper = env.CREDENTIAL_HMAC_PEPPER!;

    // Protected test app using the reusable auth middleware
    const protectedApp = express();
    protectedApp.use(requestContext);
    const auth = createAuthMiddleware({ pool, logger, pepper });
    protectedApp.get('/protected', auth, (req, res) => {
      res.status(200).json({ player_id: req.playerId });
    });
    protectedApp.use(createErrorHandler(logger));

    // Create two players
    const p1Res = await request(app).post('/api/v1/players/anonymous').send({});
    expect(p1Res.status).toBe(201);
    createdPlayerIds.push(p1Res.body.player_id);

    const p2Res = await request(app).post('/api/v1/players/anonymous').send({});
    expect(p2Res.status).toBe(201);
    createdPlayerIds.push(p2Res.body.player_id);

    // 1. Valid credential succeeds and ignores client-supplied x-player-id
    const okRes = await request(protectedApp)
      .get('/protected')
      .set('Authorization', `Bearer ${p1Res.body.player_credential}`)
      .set('x-player-id', '99999999-9999-9999-9999-999999999999');
    expect(okRes.status).toBe(200);
    expect(okRes.body.player_id).toBe(p1Res.body.player_id);

    // 2. Missing & malformed headers -> 401 AUTH_REQUIRED
    for (const header of [undefined, 'Basic abc', 'Bearer', 'Bearer not_a_valid_format']) {
      const req = request(protectedApp).get('/protected');
      if (header !== undefined) {
        req.set('Authorization', header);
      }
      const badRes = await req;
      expect(badRes.status).toBe(401);
      expect(badRes.body.code).toBe('AUTH_REQUIRED');
    }

    // 3. Unknown well-formed credential -> 401 AUTH_REQUIRED
    const unknownRes = await request(protectedApp)
      .get('/protected')
      .set('Authorization', 'Bearer rk_anon_AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA');
    expect(unknownRes.status).toBe(401);
    expect(unknownRes.body.code).toBe('AUTH_REQUIRED');

    // 4. Revoked credential -> 401 AUTH_REQUIRED
    await pool.query(
      `UPDATE public.player_credentials
       SET status = 'revoked', revoked_at = clock_timestamp()
       WHERE player_id = $1`,
      [p1Res.body.player_id]
    );
    const revokedRes = await request(protectedApp)
      .get('/protected')
      .set('Authorization', `Bearer ${p1Res.body.player_credential}`);
    expect(revokedRes.status).toBe(401);
    expect(revokedRes.body.code).toBe('AUTH_REQUIRED');

    // 5. Expired credential -> 401 AUTH_REQUIRED (keep expires_at > created_at invariant)
    await pool.query(
      `UPDATE public.player_credentials
       SET created_at = clock_timestamp() - interval '2 minutes',
           expires_at = clock_timestamp() - interval '1 minute'
       WHERE player_id = $1`,
      [p2Res.body.player_id]
    );
    const expiredRes = await request(protectedApp)
      .get('/protected')
      .set('Authorization', `Bearer ${p2Res.body.player_credential}`);
    expect(expiredRes.status).toBe(401);
    expect(expiredRes.body.code).toBe('AUTH_REQUIRED');

    // 6. Suspended player -> 401 AUTH_REQUIRED (restore p2 credential expiry first)
    await pool.query(
      `UPDATE public.player_credentials SET expires_at = NULL WHERE player_id = $1`,
      [p2Res.body.player_id]
    );
    await pool.query(`UPDATE public.players SET status = 'suspended' WHERE player_id = $1`, [
      p2Res.body.player_id
    ]);
    const suspendedRes = await request(protectedApp)
      .get('/protected')
      .set('Authorization', `Bearer ${p2Res.body.player_credential}`);
    expect(suspendedRes.status).toBe(401);
    expect(suspendedRes.body.code).toBe('AUTH_REQUIRED');
  });

  it('enforces configurable rate limiting on POST /api/v1/players/anonymous with 429 RATE_LIMITED', async () => {
    const tightEnv = { ...env, ANONYMOUS_PLAYER_RATE_LIMIT_MAX: 2 };
    const limitedApp = createApp({ env: tightEnv, logger, pool });

    const r1 = await request(limitedApp).post('/api/v1/players/anonymous').send({});
    expect(r1.status).toBe(201);
    createdPlayerIds.push(r1.body.player_id);

    const r2 = await request(limitedApp).post('/api/v1/players/anonymous').send({});
    expect(r2.status).toBe(201);
    createdPlayerIds.push(r2.body.player_id);

    const r3 = await request(limitedApp).post('/api/v1/players/anonymous').send({});
    expect(r3.status).toBe(429);
    expect(r3.body.code).toBe('RATE_LIMITED');
    expect(typeof r3.body.request_id).toBe('string');
  });
});
