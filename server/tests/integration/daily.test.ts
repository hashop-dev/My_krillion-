import 'dotenv/config';
import { execFileSync } from 'node:child_process';
import { randomUUID } from 'node:crypto';
import request from 'supertest';
import { afterAll, beforeAll, describe, expect, it } from 'vitest';
import type { Pool } from 'pg';
import { parseEnv, type AppEnv } from '../../src/config/env.js';
import { createLogger } from '../../src/logging/logger.js';
import { closeDbPool, createDbPool } from '../../src/db/pool.js';
import { createApp } from '../../src/app.js';
import { computeRequestHash } from '../../src/middleware/idempotencyHeader.js';

const hasDbUrl = Boolean(process.env.DATABASE_URL && process.env.CREDENTIAL_HMAC_PEPPER);

function runAdminSql(sql: string): void {
  execFileSync(
    'docker',
    [
      'exec',
      '-i',
      'supabase_db_rocket',
      'psql',
      '-U',
      'supabase_admin',
      '-d',
      'postgres',
      '-v',
      'ON_ERROR_STOP=1'
    ],
    { input: sql, stdio: ['pipe', 'pipe', 'pipe'] }
  );
}

function truncateAllTables(): void {
  runAdminSql(`
    TRUNCATE TABLE
      public.submissions,
      public.session_questions,
      public.question_reservations,
      public.game_sessions,
      public.idempotency_records,
      public.puzzle_questions,
      public.daily_puzzles,
      public.rarity_scores,
      public.score_versions,
      public.question_answers,
      public.accepted_aliases,
      public.entities,
      public.question_revisions,
      public.questions,
      public.data_sources,
      public.player_credentials,
      public.players;
  `);
}

describe.skipIf(!hasDbUrl)('M3B-3 integration & concurrency: daily challenge and daily sessions', () => {
  let pool: Pool;
  let env: AppEnv;
  const logger = createLogger({ NODE_ENV: 'test', LOG_LEVEL: 'silent' });
  const testPuzzleDate = '2026-12-17';
  const draftPuzzleDate = '2026-12-18';
  const svDailyId = '22222222-2222-2222-2222-222222222210';
  const publishedPuzzleId = '33333333-3333-3333-3333-333333333310';
  const draftPuzzleId = '33333333-3333-3333-3333-333333333311';

  beforeAll(() => {
    env = parseEnv({
      ...process.env,
      NODE_ENV: 'test',
      ANONYMOUS_PLAYER_RATE_LIMIT_MAX: '100'
    });
    pool = createDbPool(env, logger);

    truncateAllTables();

    // Seed 7 approved questions, private entity/alias/answer/rarity, 1 published daily puzzle, and 1 draft puzzle
    const qIds = Array.from({ length: 7 }, (_, idx) => `44444444-4444-4444-4444-44444444440${idx + 1}`);
    const qValues = qIds.map((id) => `('${id}', 'approved', 1)`).join(',\n');
    const revValues = qIds
      .map(
        (id, idx) =>
          `('${id}', 1, 'Daily Prompt ${idx + 1}', 'science', 1, 'en', 'hash_${idx + 1}', clock_timestamp())`
      )
      .join(',\n');
    const pqValues = qIds
      .map((id, idx) => `('${publishedPuzzleId}', ${idx + 1}, '${id}', 1)`)
      .join(',\n');

    runAdminSql(`
      BEGIN;
      INSERT INTO public.score_versions (score_version_id, mode, version_number, status, tier_config)
      VALUES ('${svDailyId}', 'daily', 3, 'draft', '{"tiers":["COMMON","RARE"]}'::jsonb);

      INSERT INTO public.questions (question_id, status, current_revision) VALUES ${qValues};
      INSERT INTO public.question_revisions (question_id, revision, prompt, category, difficulty, locale, content_hash, approved_at)
      VALUES ${revValues};

      INSERT INTO public.entities (entity_id, entity_type, canonical_label, locale, status)
      VALUES ('55555555-5555-5555-5555-555555555501', 'planet', 'SECRET_CANONICAL_MARS', 'en', 'active');
      INSERT INTO public.accepted_aliases (entity_id, alias_text, normalized_alias, locale, alias_type, approval_status, approved_at)
      VALUES ('55555555-5555-5555-5555-555555555501', 'SECRET_ALIAS_RED_PLANET', 'secret_alias_red_planet', 'en', 'nickname', 'approved', clock_timestamp());
      INSERT INTO public.question_answers (mapping_id, question_id, question_revision, entity_id, evidence, approval_status, approved_at)
      VALUES ('66666666-6666-6666-6666-666666666601', '${qIds[0]}', 1, '55555555-5555-5555-5555-555555555501', 'SECRET_EVIDENCE', 'approved', clock_timestamp());
      INSERT INTO public.rarity_scores (mapping_id, score_version_id, tier_code, points, rationale, source_kind)
      VALUES ('66666666-6666-6666-6666-666666666601', '${svDailyId}', 'SECRET_TIER_RARE', 60, 'SECRET_RATIONALE', 'editorial');

      UPDATE public.score_versions
      SET status = 'frozen', published_at = clock_timestamp()
      WHERE score_version_id = '${svDailyId}';

      INSERT INTO public.daily_puzzles (daily_puzzle_id, puzzle_date, status, score_version_id, rules_version, content_hash)
      VALUES ('${publishedPuzzleId}', '${testPuzzleDate}', 'draft', '${svDailyId}', 'rules-v1', 'pubhash');
      INSERT INTO public.puzzle_questions (daily_puzzle_id, position, question_id, question_revision)
      VALUES ${pqValues};
      UPDATE public.daily_puzzles SET status = 'published', published_at = clock_timestamp()
      WHERE daily_puzzle_id = '${publishedPuzzleId}';

      INSERT INTO public.daily_puzzles (daily_puzzle_id, puzzle_date, status, score_version_id, rules_version, content_hash)
      VALUES ('${draftPuzzleId}', '${draftPuzzleDate}', 'draft', '${svDailyId}', 'rules-v1', 'drafthash');
      COMMIT;
    `);
  });

  afterAll(async () => {
    if (pool) {
      await closeDbPool(pool);
    }
    truncateAllTables();
  });

  it('GET /api/v1/daily returns identical 7 public prompts without leaking answers or creating sessions', async () => {
    const app = createApp({ env, logger, pool });

    const r1 = await request(app).get(`/api/v1/daily?date=${testPuzzleDate}`);
    const r2 = await request(app).get(`/api/v1/daily?date=${testPuzzleDate}`);

    expect(r1.status).toBe(200);
    expect(r2.status).toBe(200);
    expect(r1.body).toEqual(r2.body);
    expect(r1.body.puzzle_date).toBe(testPuzzleDate);
    expect(r1.body.status).toBe('published');
    expect(r1.body.total_questions).toBe(7);
    expect(r1.body.timer_seconds).toBe(30);
    expect(r1.body.score_version_label).toBe('v3');
    expect(r1.body.items).toHaveLength(7);
    expect(r1.body.items.map((item: { position: number }) => item.position)).toEqual([1, 2, 3, 4, 5, 6, 7]);
    expect(Object.keys(r1.body.items[0]).sort()).toEqual([
      'category',
      'position',
      'prompt',
      'question_id',
      'revision'
    ]);

    const serialized = JSON.stringify(r1.body);
    expect(serialized).not.toContain('SECRET_CANONICAL_MARS');
    expect(serialized).not.toContain('SECRET_ALIAS_RED_PLANET');
    expect(serialized).not.toContain('SECRET_EVIDENCE');
    expect(serialized).not.toContain('SECRET_TIER_RARE');
    expect(serialized).not.toContain('SECRET_RATIONALE');

    const sessCount = await pool.query<{ cnt: string }>('SELECT count(*)::text AS cnt FROM public.game_sessions');
    expect(Number(sessCount.rows[0]?.cnt)).toBe(0);
  });

  it('GET /api/v1/daily rejects invalid dates and hides unpublished/missing puzzles', async () => {
    const app = createApp({ env, logger, pool });

    const badDate = await request(app).get('/api/v1/daily?date=2026-02-30');
    expect(badDate.status).toBe(400);
    expect(badDate.body.code).toBe('INVALID_DATE');

    const draftRes = await request(app).get(`/api/v1/daily?date=${draftPuzzleDate}`);
    expect(draftRes.status).toBe(404);
    expect(draftRes.body.code).toBe('DAILY_CHALLENGE_UNAVAILABLE');

    const missingRes = await request(app).get('/api/v1/daily?date=2099-01-01');
    expect(missingRes.status).toBe(404);
    expect(missingRes.body.code).toBe('DAILY_CHALLENGE_UNAVAILABLE');
  });

  it('POST /api/v1/daily/sessions creates 7 questions (1 active 30s, 6 pending NULL), zero reservations, and allows multiple sessions', async () => {
    const app = createApp({ env, logger, pool });

    // Create anonymous player
    const pRes = await request(app).post('/api/v1/players/anonymous').send({});
    expect(pRes.status).toBe(201);
    const token = pRes.body.player_credential as string;
    const playerId = pRes.body.player_id as string;

    // Auth & Idempotency-Key enforcement
    const noAuth = await request(app)
      .post('/api/v1/daily/sessions')
      .set('Idempotency-Key', randomUUID())
      .send({ date: testPuzzleDate });
    expect(noAuth.status).toBe(401);
    expect(noAuth.body.code).toBe('AUTH_REQUIRED');

    const noKey = await request(app)
      .post('/api/v1/daily/sessions')
      .set('Authorization', `Bearer ${token}`)
      .send({ date: testPuzzleDate });
    expect(noKey.status).toBe(400);
    expect(noKey.body.code).toBe('INVALID_REQUEST');

    // Forged client fields rejected
    const forged = await request(app)
      .post('/api/v1/daily/sessions')
      .set('Authorization', `Bearer ${token}`)
      .set('Idempotency-Key', randomUUID())
      .send({ date: testPuzzleDate, score: 999 });
    expect(forged.status).toBe(400);
    expect(forged.body.code).toBe('INVALID_REQUEST');

    // Create session 1
    const key1 = randomUUID();
    const s1 = await request(app)
      .post('/api/v1/daily/sessions')
      .set('Authorization', `Bearer ${token}`)
      .set('Idempotency-Key', key1)
      .send({ date: testPuzzleDate });

    expect(s1.status).toBe(201);
    expect(s1.body).toMatchObject({
      mode: 'daily',
      puzzle_date: testPuzzleDate,
      daily_puzzle_id: publishedPuzzleId,
      status: 'active',
      position: 1,
      total_questions: 7,
      score: 0,
      score_version: 3,
      current_question: {
        position: 1,
        prompt: 'Daily Prompt 1',
        category: 'science',
        revision: 1
      }
    });
    const startedMs = Date.parse(s1.body.server_time);
    const deadlineMs = Date.parse(s1.body.deadline_at);
    expect(deadlineMs - startedMs).toBe(30_000);

    // Inspect DB rows for session 1
    const sqRows = await pool.query<{
      position: number;
      state: string;
      started_at: Date | null;
      deadline_at: Date | null;
      resolved_at: Date | null;
    }>(
      `SELECT position, state, started_at, deadline_at, resolved_at
       FROM public.session_questions
       WHERE session_id = $1
       ORDER BY position ASC`,
      [s1.body.session_id]
    );
    expect(sqRows.rows).toHaveLength(7);
    expect(sqRows.rows[0]?.state).toBe('active');
    expect(sqRows.rows[0]?.started_at).not.toBeNull();
    expect(sqRows.rows[0]?.deadline_at).not.toBeNull();
    expect(
      sqRows.rows[0]!.deadline_at!.getTime() - sqRows.rows[0]!.started_at!.getTime()
    ).toBe(30_000);

    for (let i = 1; i < 7; i++) {
      expect(sqRows.rows[i]?.state).toBe('pending');
      expect(sqRows.rows[i]?.started_at).toBeNull();
      expect(sqRows.rows[i]?.deadline_at).toBeNull();
      expect(sqRows.rows[i]?.resolved_at).toBeNull();
    }

    // Zero reservations created
    const qrRes = await pool.query<{ cnt: string }>(
      'SELECT count(*)::text AS cnt FROM public.question_reservations'
    );
    expect(Number(qrRes.rows[0]?.cnt)).toBe(0);

    // Same player can create a second independent daily session for the same puzzle
    const s2 = await request(app)
      .post('/api/v1/daily/sessions')
      .set('Authorization', `Bearer ${token}`)
      .set('Idempotency-Key', randomUUID())
      .send({ date: testPuzzleDate });
    expect(s2.status).toBe(201);
    expect(s2.body.session_id).not.toBe(s1.body.session_id);

    const playerSessions = await pool.query<{ cnt: string }>(
      'SELECT count(*)::text AS cnt FROM public.game_sessions WHERE player_id = $1 AND daily_puzzle_id = $2',
      [playerId, publishedPuzzleId]
    );
    expect(Number(playerSessions.rows[0]?.cnt)).toBe(2);
  });

  it('enforces idempotency replay, reuse conflict, expired tombstone, rollback, and concurrent identical launches', async () => {
    const app = createApp({ env, logger, pool });

    const pRes = await request(app).post('/api/v1/players/anonymous').send({});
    const token = pRes.body.player_credential as string;
    const playerId = pRes.body.player_id as string;

    // 1. Concurrent identical requests (5 parallel) -> only 1 session created, all 5 return identical 201
    const concKey = randomUUID();
    const responses = await Promise.all(
      Array.from({ length: 5 }, () =>
        request(app)
          .post('/api/v1/daily/sessions')
          .set('Authorization', `Bearer ${token}`)
          .set('Idempotency-Key', concKey)
          .send({ date: testPuzzleDate })
      )
    );

    const sessionIds = new Set(responses.map((r) => r.body.session_id));
    for (const r of responses) {
      expect(r.status).toBe(201);
    }
    expect(sessionIds.size).toBe(1);

    // 2. Sequential identical replay returns same response
    const replay = await request(app)
      .post('/api/v1/daily/sessions')
      .set('Authorization', `Bearer ${token}`)
      .set('Idempotency-Key', concKey)
      .send({ date: testPuzzleDate });
    expect(replay.status).toBe(201);
    expect(replay.body.session_id).toBe(responses[0]!.body.session_id);

    // 3. Same key with different payload -> 409 IDEMPOTENCY_KEY_REUSED
    const reused = await request(app)
      .post('/api/v1/daily/sessions')
      .set('Authorization', `Bearer ${token}`)
      .set('Idempotency-Key', concKey)
      .send({ date: '2026-12-19' });
    expect(reused.status).toBe(409);
    expect(reused.body.code).toBe('IDEMPOTENCY_KEY_REUSED');

    // 4. Expired tombstone -> 409 IDEMPOTENCY_KEY_EXPIRED (matching hash) & 409 IDEMPOTENCY_KEY_REUSED (mismatched hash)
    const expKey = randomUUID();
    const expHash = computeRequestHash({
      method: 'POST',
      path: '/api/v1/daily/sessions',
      body: { date: testPuzzleDate }
    });
    const claimRes = await pool.query<{ idempotency_record_id: string }>(
      `SELECT idempotency_record_id
       FROM public.claim_idempotency_key($1, 'daily_session_create', $2, $3, interval '1 millisecond')`,
      [playerId, expKey, expHash]
    );
    await pool.query(
      `SELECT public.complete_idempotency_key($1, 201, '{"session_id":"00000000-0000-0000-0000-000000000000"}'::jsonb, NULL)`,
      [claimRes.rows[0]!.idempotency_record_id]
    );
    await pool.query('SELECT pg_sleep(0.02)');
    await pool.query('SELECT public.prune_expired_idempotency_snapshots(100)');

    const expiredRes = await request(app)
      .post('/api/v1/daily/sessions')
      .set('Authorization', `Bearer ${token}`)
      .set('Idempotency-Key', expKey)
      .send({ date: testPuzzleDate });
    expect(expiredRes.status).toBe(409);
    expect(expiredRes.body.code).toBe('IDEMPOTENCY_KEY_EXPIRED');

    const expiredReusedRes = await request(app)
      .post('/api/v1/daily/sessions')
      .set('Authorization', `Bearer ${token}`)
      .set('Idempotency-Key', expKey)
      .send({ date: '2026-12-19' });
    expect(expiredReusedRes.status).toBe(409);
    expect(expiredReusedRes.body.code).toBe('IDEMPOTENCY_KEY_REUSED');

    // 5. Failure (missing puzzle) rolls back idempotency claim completely
    const failKey = randomUUID();
    const failRes = await request(app)
      .post('/api/v1/daily/sessions')
      .set('Authorization', `Bearer ${token}`)
      .set('Idempotency-Key', failKey)
      .send({ date: '2099-01-01' });
    expect(failRes.status).toBe(404);
    expect(failRes.body.code).toBe('DAILY_CHALLENGE_UNAVAILABLE');

    const rolledBackClaim = await pool.query<{ cnt: string }>(
      `SELECT count(*)::text AS cnt
       FROM public.idempotency_records
       WHERE player_id = $1 AND idempotency_key = $2`,
      [playerId, failKey]
    );
    expect(Number(rolledBackClaim.rows[0]?.cnt)).toBe(0);
  });
});
