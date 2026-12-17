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

function makeQuestionUuid(n: number): string {
  return `77777777-7777-7777-7777-${String(n).padStart(12, '0')}`;
}

function makeMappingUuid(n: number): string {
  return `88888888-8888-8888-8888-${String(n).padStart(12, '0')}`;
}

describe.skipIf(!hasDbUrl)('M3B-4 integration & concurrency: unlimited session allocation', () => {
  let pool: Pool;
  let env: AppEnv;
  const logger = createLogger({ NODE_ENV: 'test', LOG_LEVEL: 'silent' });
  const svUnlimId = '22222222-2222-2222-2222-222222222220';
  const svDailyId = '22222222-2222-2222-2222-222222222221';
  const entityId = '55555555-5555-5555-5555-555555555520';
  const dailyPuzzleId = '33333333-3333-3333-3333-333333333320';

  beforeAll(() => {
    env = parseEnv({
      ...process.env,
      NODE_ENV: 'test',
      ANONYMOUS_PLAYER_RATE_LIMIT_MAX: '100'
    });
    pool = createDbPool(env, logger);
    truncateAllTables();

    // Seed:
    // - 15 fully eligible approved English questions (1..15)
    // - 1 approved question WITHOUT rarity_scores (16) -> must NOT be selected
    // - 1 draft question (17) -> must NOT be selected
    // - 1 published daily puzzle sharing questions 1..7 (proving daily overlap independence)
    const eligibleIds = Array.from({ length: 15 }, (_, i) => i + 1);
    const qSql = eligibleIds
      .map((n) => `('${makeQuestionUuid(n)}', 'approved', 1)`)
      .concat([
        `('${makeQuestionUuid(16)}', 'approved', 1)`,
        `('${makeQuestionUuid(17)}', 'draft', 1)`
      ])
      .join(',\n');

    const revSql = eligibleIds
      .map(
        (n) =>
          `('${makeQuestionUuid(n)}', 1, 'Unlimited Q${n}', 'science', 1, 'en', 'uhash_${n}', clock_timestamp())`
      )
      .concat([
        `('${makeQuestionUuid(16)}', 1, 'Ineligible NoScore Q16', 'science', 1, 'en', 'uhash_16', clock_timestamp())`,
        `('${makeQuestionUuid(17)}', 1, 'Ineligible Draft Q17', 'science', 1, 'en', 'uhash_17', NULL)`
      ])
      .join(',\n');

    const qaSql = eligibleIds
      .concat([16])
      .map(
        (n) =>
          `('${makeMappingUuid(n)}', '${makeQuestionUuid(n)}', 1, '${entityId}', 'SECRET_EVIDENCE_${n}', 'approved', clock_timestamp())`
      )
      .join(',\n');

    const rsSql = eligibleIds
      .map(
        (n) =>
          `('${makeMappingUuid(n)}', '${svUnlimId}', 'COMMON', 10, 'Editorial', 'editorial')`
      )
      .join(',\n');

    const pqSql = Array.from({ length: 7 }, (_, idx) => idx + 1)
      .map((pos) => `('${dailyPuzzleId}', ${pos}, '${makeQuestionUuid(pos)}', 1)`)
      .join(',\n');

    runAdminSql(`
      BEGIN;
      INSERT INTO public.score_versions (score_version_id, mode, version_number, status, tier_config)
      VALUES
        ('${svUnlimId}', 'unlimited', 1, 'draft', '{"tiers":["COMMON"]}'::jsonb),
        ('${svDailyId}', 'daily', 1, 'draft', '{"tiers":["COMMON"]}'::jsonb);

      INSERT INTO public.entities (entity_id, entity_type, canonical_label, locale, status)
      VALUES ('${entityId}', 'planet', 'SECRET_CANONICAL_EARTH', 'en', 'active');

      INSERT INTO public.questions (question_id, status, current_revision) VALUES ${qSql};
      INSERT INTO public.question_revisions (question_id, revision, prompt, category, difficulty, locale, content_hash, approved_at)
      VALUES ${revSql};
      INSERT INTO public.question_answers (mapping_id, question_id, question_revision, entity_id, evidence, approval_status, approved_at)
      VALUES ${qaSql};
      INSERT INTO public.rarity_scores (mapping_id, score_version_id, tier_code, points, rationale, source_kind)
      VALUES ${rsSql};

      UPDATE public.score_versions SET status = 'active', published_at = clock_timestamp() WHERE score_version_id = '${svUnlimId}';
      UPDATE public.score_versions SET status = 'frozen', published_at = clock_timestamp() WHERE score_version_id = '${svDailyId}';

      INSERT INTO public.daily_puzzles (daily_puzzle_id, puzzle_date, status, score_version_id, rules_version, content_hash)
      VALUES ('${dailyPuzzleId}', '2026-12-17', 'draft', '${svDailyId}', 'rules-v1', 'dhash');
      INSERT INTO public.puzzle_questions (daily_puzzle_id, position, question_id, question_revision)
      VALUES ${pqSql};
      UPDATE public.daily_puzzles SET status = 'published', published_at = clock_timestamp()
      WHERE daily_puzzle_id = '${dailyPuzzleId}';
      COMMIT;
    `);
  });

  afterAll(async () => {
    if (pool) {
      await closeDbPool(pool);
    }
    truncateAllTables();
  });

  it('validates auth, idempotency header, strict body, and unsupported locale (422 UNSUPPORTED_LOCALE)', async () => {
    const app = createApp({ env, logger, pool });

    const pRes = await request(app).post('/api/v1/players/anonymous').send({});
    const token = pRes.body.player_credential as string;

    const noAuth = await request(app)
      .post('/api/v1/sessions')
      .set('Idempotency-Key', randomUUID())
      .send({ mode: 'unlimited' });
    expect(noAuth.status).toBe(401);
    expect(noAuth.body.code).toBe('AUTH_REQUIRED');

    const noKey = await request(app)
      .post('/api/v1/sessions')
      .set('Authorization', `Bearer ${token}`)
      .send({ mode: 'unlimited' });
    expect(noKey.status).toBe(400);
    expect(noKey.body.code).toBe('INVALID_REQUEST');

    const forged = await request(app)
      .post('/api/v1/sessions')
      .set('Authorization', `Bearer ${token}`)
      .set('Idempotency-Key', randomUUID())
      .send({ mode: 'unlimited', score: 999 });
    expect(forged.status).toBe(400);
    expect(forged.body.code).toBe('INVALID_REQUEST');

    const badLocale = await request(app)
      .post('/api/v1/sessions')
      .set('Authorization', `Bearer ${token}`)
      .set('Idempotency-Key', randomUUID())
      .send({ mode: 'unlimited', locale: 'fr' });
    expect(badLocale.status).toBe(422);
    expect(badLocale.body.code).toBe('UNSUPPORTED_LOCALE');
  });

  it('executes concurrent launches across independent DB pools with disjoint reservations, exact exhaustion, idempotency, and permanent abandonment', async () => {
    // Use 3 separate pg.Pools (simulating independent database connections)
    const poolA = createDbPool(env, logger);
    const poolB = createDbPool(env, logger);
    const poolC = createDbPool(env, logger);

    try {
      const appA = createApp({ env, logger, pool: poolA });
      const appB = createApp({ env, logger, pool: poolB });
      const appC = createApp({ env, logger, pool: poolC });

      const p1 = await request(appA).post('/api/v1/players/anonymous').send({});
      const p2 = await request(appB).post('/api/v1/players/anonymous').send({});
      const p3 = await request(appC).post('/api/v1/players/anonymous').send({});
      const t1 = p1.body.player_credential as string;
      const t2 = p2.body.player_credential as string;
      const t3 = p3.body.player_credential as string;
      const pid1 = p1.body.player_id as string;

      // Daily session on overlapping questions 1..7 succeeds independently before/alongside unlimited
      const dailyRes = await request(appA)
        .post('/api/v1/daily/sessions')
        .set('Authorization', `Bearer ${t1}`)
        .set('Idempotency-Key', randomUUID())
        .send({ date: '2026-12-17' });
      expect(dailyRes.status).toBe(201);

      // Launch 3 simultaneous unlimited sessions when exactly 15 eligible questions exist:
      // Expected: 2 succeed (7 + 7 = 14 disjoint questions) and 1 fails 409 QUESTION_POOL_EXHAUSTED (available_count: 1)
      const exhaustKey = randomUUID();
      const [rA, rB, rC] = await Promise.all([
        request(appA)
          .post('/api/v1/sessions')
          .set('Authorization', `Bearer ${t1}`)
          .set('Idempotency-Key', randomUUID())
          .send({ mode: 'unlimited' }),
        request(appB)
          .post('/api/v1/sessions')
          .set('Authorization', `Bearer ${t2}`)
          .set('Idempotency-Key', randomUUID())
          .send({ mode: 'unlimited' }),
        request(appC)
          .post('/api/v1/sessions')
          .set('Authorization', `Bearer ${t3}`)
          .set('Idempotency-Key', exhaustKey)
          .send({ mode: 'unlimited' })
      ]);

      const all = [rA, rB, rC];
      const successes = all.filter((r) => r.status === 201);
      const exhausted = all.filter((r) => r.status === 409);

      expect(successes).toHaveLength(2);
      expect(exhausted).toHaveLength(1);
      expect(exhausted[0]!.body).toMatchObject({
        code: 'QUESTION_POOL_EXHAUSTED',
        details: {
          required_count: 7,
          available_count: 1
        }
      });

      // Verify zero leaked answers or session_credential
      for (const s of successes) {
        expect(s.body.mode).toBe('unlimited');
        expect(s.body.status).toBe('active');
        expect(s.body.position).toBe(1);
        expect(s.body.total_questions).toBe(7);
        expect(s.body.score).toBe(0);
        expect(s.body.score_version).toBe(1);
        expect(s.body.session_credential).toBeUndefined();
        expect(Date.parse(s.body.deadline_at) - Date.parse(s.body.server_time)).toBe(30_000);
        expect(JSON.stringify(s.body)).not.toContain('SECRET_CANONICAL_EARTH');
        expect(JSON.stringify(s.body)).not.toContain('SECRET_EVIDENCE');
      }

      // Verify 14 disjoint reservations + 14 session_questions (1 active, 6 pending each)
      const resRows = await pool.query<{ session_id: string; question_id: string }>(
        'SELECT session_id, question_id FROM public.question_reservations'
      );
      expect(resRows.rows).toHaveLength(14);
      const uniqueReservedQuestions = new Set(resRows.rows.map((r) => r.question_id));
      expect(uniqueReservedQuestions.size).toBe(14);
      // Ineligible Q16 & Q17 were never picked
      expect(uniqueReservedQuestions.has(makeQuestionUuid(16))).toBe(false);
      expect(uniqueReservedQuestions.has(makeQuestionUuid(17))).toBe(false);

      for (const s of successes) {
        const sq = await pool.query<{
          position: number;
          state: string;
          started_at: Date | null;
          deadline_at: Date | null;
        }>(
          `SELECT position, state, started_at, deadline_at
           FROM public.session_questions
           WHERE session_id = $1
           ORDER BY position ASC`,
          [s.body.session_id]
        );
        expect(sq.rows).toHaveLength(7);
        expect(sq.rows[0]!.state).toBe('active');
        expect(sq.rows[0]!.deadline_at!.getTime() - sq.rows[0]!.started_at!.getTime()).toBe(30_000);
        for (let i = 1; i < 7; i++) {
          expect(sq.rows[i]!.state).toBe('pending');
          expect(sq.rows[i]!.started_at).toBeNull();
          expect(sq.rows[i]!.deadline_at).toBeNull();
        }
      }

      // Verify a fresh launch attempt hits 409 QUESTION_POOL_EXHAUSTED and rolls back its idempotency claim
      const exhaustKey2 = randomUUID();
      const exhaustRes2 = await request(appC)
        .post('/api/v1/sessions')
        .set('Authorization', `Bearer ${t3}`)
        .set('Idempotency-Key', exhaustKey2)
        .send({ mode: 'unlimited' });
      expect(exhaustRes2.status).toBe(409);
      expect(exhaustRes2.body.code).toBe('QUESTION_POOL_EXHAUSTED');

      const failedClaimRows = await pool.query<{ cnt: string }>(
        'SELECT count(*)::text AS cnt FROM public.idempotency_records WHERE idempotency_key = $1',
        [exhaustKey2]
      );
      expect(Number(failedClaimRows.rows[0]?.cnt)).toBe(0);

      // Mark one unlimited session abandoned; reservations remain permanently unavailable
      await pool.query(
        `UPDATE public.game_sessions SET status = 'abandoned' WHERE session_id = $1`,
        [successes[0]!.body.session_id]
      );
      await pool.query(
        `UPDATE public.question_reservations SET reservation_status = 'abandoned' WHERE session_id = $1`,
        [successes[0]!.body.session_id]
      );

      // Retry with another launch -> still 409 QUESTION_POOL_EXHAUSTED (available_count: 1)
      const afterAbandon = await request(appA)
        .post('/api/v1/sessions')
        .set('Authorization', `Bearer ${t1}`)
        .set('Idempotency-Key', exhaustKey)
        .send({ mode: 'unlimited' });
      expect(afterAbandon.status).toBe(409);
      expect(afterAbandon.body.code).toBe('QUESTION_POOL_EXHAUSTED');
      expect(afterAbandon.body.details.available_count).toBe(1);

      // Idempotency checks on a successful unlimited launch (replay, reused, expired)
      const replayKey = randomUUID();
      // Add 7 more eligible questions so a fresh launch succeeds
      const extraIds = Array.from({ length: 7 }, (_, i) => 20 + i);
      const svUnlim2 = '22222222-2222-2222-2222-222222222229';
      runAdminSql(`
        BEGIN;
        INSERT INTO public.score_versions (score_version_id, mode, version_number, status, tier_config)
        VALUES ('${svUnlim2}', 'unlimited', 2, 'draft', '{"tiers":["COMMON"]}'::jsonb);
        INSERT INTO public.questions (question_id, status, current_revision)
        VALUES ${extraIds.map((n) => `('${makeQuestionUuid(n)}', 'approved', 1)`).join(',')};
        INSERT INTO public.question_revisions (question_id, revision, prompt, category, difficulty, locale, content_hash, approved_at)
        VALUES ${extraIds.map((n) => `('${makeQuestionUuid(n)}', 1, 'Extra Q${n}', 'science', 1, 'en', 'eh_${n}', clock_timestamp())`).join(',')};
        INSERT INTO public.question_answers (mapping_id, question_id, question_revision, entity_id, evidence, approval_status, approved_at)
        VALUES ${extraIds.map((n) => `('${makeMappingUuid(n)}', '${makeQuestionUuid(n)}', 1, '${entityId}', 'ev', 'approved', clock_timestamp())`).join(',')};
        INSERT INTO public.rarity_scores (mapping_id, score_version_id, tier_code, points, rationale, source_kind)
        VALUES ${extraIds.map((n) => `('${makeMappingUuid(n)}', '${svUnlim2}', 'COMMON', 10, 'Editorial', 'editorial')`).join(',')};
        UPDATE public.score_versions SET status = 'active', published_at = clock_timestamp() WHERE score_version_id = '${svUnlim2}';
        COMMIT;
      `);

      const ok1 = await request(appA)
        .post('/api/v1/sessions')
        .set('Authorization', `Bearer ${t1}`)
        .set('Idempotency-Key', replayKey)
        .send({ mode: 'unlimited' });
      expect(ok1.status).toBe(201);

      const okReplay = await request(appA)
        .post('/api/v1/sessions')
        .set('Authorization', `Bearer ${t1}`)
        .set('Idempotency-Key', replayKey)
        .send({ mode: 'unlimited' });
      expect(okReplay.status).toBe(201);
      expect(okReplay.body.session_id).toBe(ok1.body.session_id);

      const reused = await request(appA)
        .post('/api/v1/sessions')
        .set('Authorization', `Bearer ${t1}`)
        .set('Idempotency-Key', replayKey)
        .send({ mode: 'unlimited', locale: 'en' });
      expect(reused.status).toBe(409);
      expect(reused.body.code).toBe('IDEMPOTENCY_KEY_REUSED');

      // Expired tombstone -> 409 IDEMPOTENCY_KEY_EXPIRED
      const expKey = randomUUID();
      const expHash = computeRequestHash({
        method: 'POST',
        path: '/api/v1/sessions',
        body: { mode: 'unlimited' }
      });
      const expClaim = await pool.query<{ idempotency_record_id: string }>(
        `SELECT idempotency_record_id
         FROM public.claim_idempotency_key($1, 'unlimited_session_create', $2, $3, interval '1 millisecond')`,
        [pid1, expKey, expHash]
      );
      await pool.query(
        `SELECT public.complete_idempotency_key($1, 201, '{"session_id":"00000000-0000-0000-0000-000000000000"}'::jsonb, NULL)`,
        [expClaim.rows[0]!.idempotency_record_id]
      );
      await pool.query('SELECT pg_sleep(0.02)');
      await pool.query('SELECT public.prune_expired_idempotency_snapshots(100)');

      const expRes = await request(appA)
        .post('/api/v1/sessions')
        .set('Authorization', `Bearer ${t1}`)
        .set('Idempotency-Key', expKey)
        .send({ mode: 'unlimited' });
      expect(expRes.status).toBe(409);
      expect(expRes.body.code).toBe('IDEMPOTENCY_KEY_EXPIRED');
    } finally {
      await Promise.all([closeDbPool(poolA), closeDbPool(poolB), closeDbPool(poolC)]);
    }
  });
});
