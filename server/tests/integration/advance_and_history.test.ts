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

function makeQId(n: number): string {
  return `bbbbbbbb-bbbb-bbbb-bbbb-${String(n).padStart(12, '0')}`;
}
function makeMId(n: number): string {
  return `cccccccc-cccc-cccc-cccc-${String(n).padStart(12, '0')}`;
}

describe.skipIf(!hasDbUrl)('M3B-6 integration & concurrency: session advance and player history', () => {
  let pool: Pool;
  let env: AppEnv;
  const logger = createLogger({ NODE_ENV: 'test', LOG_LEVEL: 'silent' });
  const svDailyId = '22222222-2222-2222-2222-222222222240';
  const svUnlimId = '22222222-2222-2222-2222-222222222241';
  const dailyPuzzleId = '33333333-3333-3333-3333-333333333340';
  const puzzleDate = '2026-12-17';
  const entityMarsId = '55555555-5555-5555-5555-555555555541';

  beforeAll(() => {
    env = parseEnv({
      ...process.env,
      NODE_ENV: 'test',
      ANONYMOUS_PLAYER_RATE_LIMIT_MAX: '100'
    });
    pool = createDbPool(env, logger);
    truncateAllTables();

    const allN = Array.from({ length: 14 }, (_, i) => i + 1);
    runAdminSql(`
      BEGIN;
      INSERT INTO public.score_versions (score_version_id, mode, version_number, status, tier_config)
      VALUES
        ('${svDailyId}', 'daily', 1, 'draft', '{"tiers":["RARE"]}'::jsonb),
        ('${svUnlimId}', 'unlimited', 1, 'draft', '{"tiers":["COMMON"]}'::jsonb);

      INSERT INTO public.entities (entity_id, entity_type, canonical_label, locale, status)
      VALUES ('${entityMarsId}', 'planet', 'Mars', 'en', 'active');

      INSERT INTO public.questions (question_id, status, current_revision)
      VALUES ${allN.map((n) => `('${makeQId(n)}', 'approved', 1)`).join(',')};

      INSERT INTO public.question_revisions (question_id, revision, prompt, category, difficulty, locale, content_hash, approved_at)
      VALUES ${allN.map((n) => `('${makeQId(n)}', 1, 'Advance Prompt Q${n}', 'science', 1, 'en', 'ah_${n}', clock_timestamp())`).join(',')};

      INSERT INTO public.question_answers (mapping_id, question_id, question_revision, entity_id, evidence, approval_status, approved_at)
      VALUES ${allN.map((n) => `('${makeMId(n)}', '${makeQId(n)}', 1, '${entityMarsId}', 'Mars evidence', 'approved', clock_timestamp())`).join(',')};

      INSERT INTO public.rarity_scores (mapping_id, score_version_id, tier_code, points, rationale, source_kind)
      VALUES
        ${allN.map((n) => `('${makeMId(n)}', '${svDailyId}', 'RARE', 60, 'Daily score', 'editorial')`).join(',')},
        ${allN.map((n) => `('${makeMId(n)}', '${svUnlimId}', 'COMMON', 10, 'Unlim score', 'editorial')`).join(',')};

      UPDATE public.score_versions SET status = 'frozen', published_at = clock_timestamp() WHERE score_version_id = '${svDailyId}';
      UPDATE public.score_versions SET status = 'active', published_at = clock_timestamp() WHERE score_version_id = '${svUnlimId}';

      INSERT INTO public.daily_puzzles (daily_puzzle_id, puzzle_date, status, score_version_id, rules_version, content_hash)
      VALUES ('${dailyPuzzleId}', '${puzzleDate}', 'draft', '${svDailyId}', 'v1', 'dhash');
      INSERT INTO public.puzzle_questions (daily_puzzle_id, position, question_id, question_revision)
      VALUES ${Array.from({ length: 7 }, (_, i) => `('${dailyPuzzleId}', ${i + 1}, '${makeQId(i + 1)}', 1)`).join(',')};
      UPDATE public.daily_puzzles SET status = 'published', published_at = clock_timestamp() WHERE daily_puzzle_id = '${dailyPuzzleId}';
      COMMIT;
    `);
  });

  afterAll(async () => {
    if (pool) {
      await closeDbPool(pool);
    }
    truncateAllTables();
  });

  it('advances positions 1->7 with PostgreSQL 30s timers, rejects premature/stale advance, handles idempotency & Q7 completion', async () => {
    const app = createApp({ env, logger, pool });

    const pRes = await request(app).post('/api/v1/players/anonymous').send({});
    const token = pRes.body.player_credential as string;
    const playerId = pRes.body.player_id as string;

    const launch = await request(app)
      .post('/api/v1/daily/sessions')
      .set('Authorization', `Bearer ${token}`)
      .set('Idempotency-Key', randomUUID())
      .send({ date: puzzleDate });
    const sessionId = launch.body.session_id as string;

    // 1. Premature advance while Q1 is still active -> 409 SESSION_NOT_READY (and rolls back claim)
    const notReadyKey = randomUUID();
    const notReady = await request(app)
      .post(`/api/v1/sessions/${sessionId}/advance`)
      .set('Authorization', `Bearer ${token}`)
      .set('Idempotency-Key', notReadyKey)
      .send({ expected_position: 1 });
    expect(notReady.status).toBe(409);
    expect(notReady.body.code).toBe('SESSION_NOT_READY');

    // 2. Submit correct answer on Q1 -> 60 pts
    const sub1 = await request(app)
      .post(`/api/v1/sessions/${sessionId}/questions/1/submissions`)
      .set('Authorization', `Bearer ${token}`)
      .set('Idempotency-Key', randomUUID())
      .send({ answer: 'Mars' });
    expect(sub1.status).toBe(200);
    expect(sub1.body.score_awarded).toBe(60);

    // 3. Stale expected_position: 2 while current is 1 -> 409 POSITION_CONFLICT
    const stalePos = await request(app)
      .post(`/api/v1/sessions/${sessionId}/advance`)
      .set('Authorization', `Bearer ${token}`)
      .set('Idempotency-Key', randomUUID())
      .send({ expected_position: 2 });
    expect(stalePos.status).toBe(409);
    expect(stalePos.body.code).toBe('POSITION_CONFLICT');

    // 4. Concurrent identical advance (1->2) across two independent pools using notReadyKey (proving rollback released it!)
    const poolA = createDbPool(env, logger);
    const poolB = createDbPool(env, logger);
    try {
      const appA = createApp({ env, logger, pool: poolA });
      const appB = createApp({ env, logger, pool: poolB });

      const [advA, advB] = await Promise.all([
        request(appA)
          .post(`/api/v1/sessions/${sessionId}/advance`)
          .set('Authorization', `Bearer ${token}`)
          .set('Idempotency-Key', notReadyKey)
          .send({ expected_position: 1 }),
        request(appB)
          .post(`/api/v1/sessions/${sessionId}/advance`)
          .set('Authorization', `Bearer ${token}`)
          .set('Idempotency-Key', notReadyKey)
          .send({ expected_position: 1 })
      ]);

      expect(advA.status).toBe(200);
      expect(advB.status).toBe(200);
      expect(advA.body).toEqual(advB.body);
      expect(advA.body).toMatchObject({
        session_id: sessionId,
        status: 'active',
        position: 2,
        total_questions: 7,
        score: 60,
        current_question: {
          position: 2,
          prompt: 'Advance Prompt Q2',
          category: 'science',
          revision: 1
        }
      });
      expect(Date.parse(advA.body.deadline_at) - Date.parse(advA.body.server_time)).toBe(30_000);

      // Same key with different payload -> 409 IDEMPOTENCY_KEY_REUSED
      const reused = await request(appA)
        .post(`/api/v1/sessions/${sessionId}/advance`)
        .set('Authorization', `Bearer ${token}`)
        .set('Idempotency-Key', notReadyKey)
        .send({ expected_position: 2 });
      expect(reused.status).toBe(409);
      expect(reused.body.code).toBe('IDEMPOTENCY_KEY_REUSED');

      // Expired tombstone -> 409 IDEMPOTENCY_KEY_EXPIRED
      const expKey = randomUUID();
      const expHash = computeRequestHash({
        method: 'POST',
        path: `/api/v1/sessions/${sessionId}/advance`,
        body: {}
      });
      const expClaim = await pool.query<{ idempotency_record_id: string }>(
        `SELECT idempotency_record_id
         FROM public.claim_idempotency_key($1, 'session_advance', $2, $3, interval '1 millisecond')`,
        [playerId, expKey, expHash]
      );
      await pool.query(
        `SELECT public.complete_idempotency_key($1, 200, '{"status":"active"}'::jsonb, $2)`,
        [expClaim.rows[0]!.idempotency_record_id, sessionId]
      );
      await pool.query('SELECT pg_sleep(0.02)');
      await pool.query('SELECT public.prune_expired_idempotency_snapshots(100)');

      const expRes = await request(appA)
        .post(`/api/v1/sessions/${sessionId}/advance`)
        .set('Authorization', `Bearer ${token}`)
        .set('Idempotency-Key', expKey)
        .send({});
      expect(expRes.status).toBe(409);
      expect(expRes.body.code).toBe('IDEMPOTENCY_KEY_EXPIRED');
    } finally {
      await Promise.all([closeDbPool(poolA), closeDbPool(poolB)]);
    }

    // 5. Play Q2..Q6 via submissions + advance
    for (let pos = 2; pos <= 6; pos++) {
      const s = await request(app)
        .post(`/api/v1/sessions/${sessionId}/questions/${pos}/submissions`)
        .set('Authorization', `Bearer ${token}`)
        .set('Idempotency-Key', randomUUID())
        .send({ answer: 'Mars' });
      expect(s.status).toBe(200);
      expect(s.body.outcome).toBe('correct');

      const a = await request(app)
        .post(`/api/v1/sessions/${sessionId}/advance`)
        .set('Authorization', `Bearer ${token}`)
        .set('Idempotency-Key', randomUUID())
        .send({ expected_position: pos });
      expect(a.status).toBe(200);
      expect(a.body.position).toBe(pos + 1);
    }

    // 6. Test advance after timeout on Q7 (simulate Q7 expired via a fresh 7-question session where Q1..6 timed_out and Q7 active past deadline)
    const expSessId = randomUUID();
    runAdminSql(`
      BEGIN;
      INSERT INTO public.game_sessions (session_id, player_id, mode, daily_puzzle_id, score_version_id, status, started_at)
      VALUES ('${expSessId}', '${playerId}', 'daily', '${dailyPuzzleId}', '${svDailyId}', 'active', clock_timestamp() - interval '4 minutes');
      INSERT INTO public.session_questions (session_id, mode, daily_puzzle_id, position, question_id, question_revision, state, started_at, deadline_at, resolved_at, score_awarded)
      VALUES
        ${Array.from({ length: 6 }, (_, i) => `('${expSessId}', 'daily', '${dailyPuzzleId}', ${i + 1}, '${makeQId(i + 1)}', 1, 'timed_out', clock_timestamp() - interval '2 minutes', clock_timestamp() - interval '90 seconds', clock_timestamp() - interval '90 seconds', 0)`).join(',')},
        ('${expSessId}', 'daily', '${dailyPuzzleId}', 7, '${makeQId(7)}', 1, 'active', clock_timestamp() - interval '35 seconds', clock_timestamp() - interval '5 seconds', NULL, 0);
      COMMIT;
    `);

    const advQ7 = await request(app)
      .post(`/api/v1/sessions/${expSessId}/advance`)
      .set('Authorization', `Bearer ${token}`)
      .set('Idempotency-Key', randomUUID())
      .send({ expected_position: 7 });
    expect(advQ7.status).toBe(200);
    expect(advQ7.body).toMatchObject({
      session_id: expSessId,
      status: 'completed',
      position: 7,
      total_questions: 7,
      final_score: 0,
      score_version: 1
    });
    expect(advQ7.body.outcomes).toHaveLength(7);
  });

  it('GET /api/v1/history enforces ownership, filters, limits, cursor pagination, and zero answer exposure', async () => {
    const app = createApp({ env, logger, pool });

    const p1 = await request(app).post('/api/v1/players/anonymous').send({});
    const p2 = await request(app).post('/api/v1/players/anonymous').send({});
    const t1 = p1.body.player_credential as string;
    const t2 = p2.body.player_credential as string;

    // Create 23 daily sessions for p1, 1 unlimited session for p1, and 2 daily sessions for p2
    for (let i = 0; i < 23; i++) {
      const r = await request(app)
        .post('/api/v1/daily/sessions')
        .set('Authorization', `Bearer ${t1}`)
        .set('Idempotency-Key', randomUUID())
        .send({ date: puzzleDate });
      expect(r.status).toBe(201);
    }

    const u1 = await request(app)
      .post('/api/v1/sessions')
      .set('Authorization', `Bearer ${t1}`)
      .set('Idempotency-Key', randomUUID())
      .send({ mode: 'unlimited' });
    expect(u1.status).toBe(201);

    for (let i = 0; i < 2; i++) {
      const r = await request(app)
        .post('/api/v1/daily/sessions')
        .set('Authorization', `Bearer ${t2}`)
        .set('Idempotency-Key', randomUUID())
        .send({ date: puzzleDate });
      expect(r.status).toBe(201);
    }

    // Invalid mode, limit, cursor
    const badMode = await request(app)
      .get('/api/v1/history?mode=arcade')
      .set('Authorization', `Bearer ${t1}`);
    expect(badMode.status).toBe(400);
    expect(badMode.body.code).toBe('INVALID_MODE');

    const badLimit = await request(app)
      .get('/api/v1/history?limit=51')
      .set('Authorization', `Bearer ${t1}`);
    expect(badLimit.status).toBe(400);
    expect(badLimit.body.code).toBe('INVALID_REQUEST');

    const badCursor = await request(app)
      .get('/api/v1/history?cursor=invalid_cursor')
      .set('Authorization', `Bearer ${t1}`);
    expect(badCursor.status).toBe(400);
    expect(badCursor.body.code).toBe('INVALID_CURSOR');

    // Default limit = 20 across all modes for p1 (24 total: 23 daily + 1 unlimited)
    const page1 = await request(app)
      .get('/api/v1/history')
      .set('Authorization', `Bearer ${t1}`);
    expect(page1.status).toBe(200);
    expect(page1.body.items).toHaveLength(20);
    expect(typeof page1.body.next_cursor).toBe('string');

    const page2 = await request(app)
      .get(`/api/v1/history?cursor=${encodeURIComponent(page1.body.next_cursor)}`)
      .set('Authorization', `Bearer ${t1}`);
    expect(page2.status).toBe(200);
    expect(page2.body.items).toHaveLength(4);
    expect(page2.body.next_cursor).toBeNull();

    // No duplicates or omissions across pages
    const allIds = [...page1.body.items, ...page2.body.items].map(
      (item: { session_id: string }) => item.session_id
    );
    expect(new Set(allIds).size).toBe(24);

    // Filter mode=unlimited
    const unlimOnly = await request(app)
      .get('/api/v1/history?mode=unlimited&limit=50')
      .set('Authorization', `Bearer ${t1}`);
    expect(unlimOnly.status).toBe(200);
    expect(unlimOnly.body.items).toHaveLength(1);
    expect(unlimOnly.body.items[0]).toMatchObject({
      session_id: u1.body.session_id,
      mode: 'unlimited',
      question_count: 7
    });
    expect(unlimOnly.body.items[0].puzzle_date).toBeUndefined();

    // Filter mode=daily for p2 (ownership isolation: sees only its 2 sessions)
    const p2Daily = await request(app)
      .get('/api/v1/history?mode=daily')
      .set('Authorization', `Bearer ${t2}`);
    expect(p2Daily.status).toBe(200);
    expect(p2Daily.body.items).toHaveLength(2);
    expect(p2Daily.body.items[0].puzzle_date).toBe(puzzleDate);
    expect(JSON.stringify(p2Daily.body)).not.toContain('Mars');
    expect(JSON.stringify(p2Daily.body)).not.toContain('Advance Prompt');
  });
});
