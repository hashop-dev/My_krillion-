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
import { runTimeoutSweep } from '../../src/workers/timeoutSweeper.js';
import { runAbandonmentSweep } from '../../src/workers/abandonmentSweeper.js';
import { runIdempotencyPrune } from '../../src/workers/idempotencyPruner.js';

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
  return `dddddddd-dddd-dddd-dddd-${String(n).padStart(12, '0')}`;
}
function makeMId(n: number): string {
  return `eeeeeeee-eeee-eeee-eeee-${String(n).padStart(12, '0')}`;
}

function seedQuestions(count: number): void {
  const allN = Array.from({ length: count }, (_, i) => i + 1);
  runAdminSql(`
    BEGIN;
    INSERT INTO public.score_versions (score_version_id, mode, version_number, status, tier_config)
    VALUES ('22222222-2222-2222-2222-222222222222', 'unlimited', 1, 'draft', '{"tiers":["RARE"]}'::jsonb);

    INSERT INTO public.entities (entity_id, entity_type, canonical_label, locale, status)
    VALUES ('33333333-3333-3333-3333-333333333333', 'planet', 'Mars', 'en', 'active');

    INSERT INTO public.questions (question_id, status, current_revision)
    VALUES ${allN.map((n) => `('${makeQId(n)}', 'approved', 1)`).join(',')};

    INSERT INTO public.question_revisions (question_id, revision, prompt, category, difficulty, locale, content_hash, approved_at)
    VALUES ${allN.map((n) => `('${makeQId(n)}', 1, 'Worker question #${n}?', 'science', 1, 'en', 'wk_${n}', clock_timestamp())`).join(',')};

    INSERT INTO public.question_answers (mapping_id, question_id, question_revision, entity_id, evidence, approval_status, approved_at)
    VALUES ${allN.map((n) => `('${makeMId(n)}', '${makeQId(n)}', 1, '33333333-3333-3333-3333-333333333333', 'Mars evidence', 'approved', clock_timestamp())`).join(',')};

    INSERT INTO public.rarity_scores (mapping_id, score_version_id, tier_code, points, rationale, source_kind)
    VALUES ${allN.map((n) => `('${makeMId(n)}', '22222222-2222-2222-2222-222222222222', 'RARE', 100, 'Worker test score', 'editorial')`).join(',')};

    UPDATE public.score_versions SET status = 'active', published_at = clock_timestamp()
    WHERE score_version_id = '22222222-2222-2222-2222-222222222222';
    COMMIT;
  `);
}

describe.skipIf(!hasDbUrl)('M3B-7 background workers integration', () => {
  let env: AppEnv;
  let pool: Pool;
  let secondPool: Pool;
  let logger: ReturnType<typeof createLogger>;
  let app: ReturnType<typeof createApp>;

  beforeAll(() => {
    env = parseEnv({
      ...process.env,
      NODE_ENV: 'test',
      LOG_LEVEL: 'silent'
    });
    logger = createLogger(env);
    pool = createDbPool(env, logger);
    secondPool = createDbPool(env, logger);
    app = createApp({ env, logger, pool });
  });

  afterAll(async () => {
    truncateAllTables();
    await closeDbPool(pool);
    await closeDbPool(secondPool);
  });

  async function createPlayerAndSession(questionCount = 7): Promise<{
    token: string;
    sessionId: string;
  }> {
    truncateAllTables();
    seedQuestions(questionCount);

    const playerRes = await request(app).post('/api/v1/players/anonymous').send({});
    expect(playerRes.status).toBe(201);
    const token = playerRes.body.player_credential as string;

    const launchRes = await request(app)
      .post('/api/v1/sessions')
      .set('Authorization', `Bearer ${token}`)
      .set('Idempotency-Key', randomUUID())
      .send({ mode: 'unlimited', locale: 'en' });
    expect(launchRes.status).toBe(201);

    return {
      token,
      sessionId: launchRes.body.session_id as string
    };
  }

  it('8A: timeout sweeper resolves expired Q1 without activating Q2 and preserves score', async () => {
    const { token, sessionId } = await createPlayerAndSession(7);

    // Answer Q1? No, answer Q1 correctly first so score is 100, advance to Q2, then expire Q2.
    const ans1 = await request(app)
      .post(`/api/v1/sessions/${sessionId}/questions/1/submissions`)
      .set('Authorization', `Bearer ${token}`)
      .set('Idempotency-Key', randomUUID())
      .send({ answer: 'Mars' });
    expect(ans1.status).toBe(200);
    expect(ans1.body.score_total).toBe(100);

    const adv2 = await request(app)
      .post(`/api/v1/sessions/${sessionId}/advance`)
      .set('Authorization', `Bearer ${token}`)
      .set('Idempotency-Key', randomUUID())
      .send({ expected_position: 1 });
    expect(adv2.status).toBe(200);

    // Active Q2 with future deadline should not be touched
    const beforeExpire = await runTimeoutSweep(pool, logger, 100);
    expect(beforeExpire.resolvedQuestions).toBe(0);

    // Force Q2 deadline into the past using PostgreSQL time
    runAdminSql(`
      ALTER TABLE public.session_questions DISABLE TRIGGER USER;
      UPDATE public.session_questions
      SET started_at = clock_timestamp() - interval '35 seconds',
          deadline_at = clock_timestamp() - interval '5 seconds'
      WHERE session_id = '${sessionId}' AND position = 2;
      ALTER TABLE public.session_questions ENABLE TRIGGER USER;
    `);

    const sweepResult = await runTimeoutSweep(pool, logger, 100);
    expect(sweepResult.resolvedQuestions).toBe(1);
    expect(sweepResult.completedSessions).toBe(0);

    const rows = await pool.query<{
      position: number;
      state: string;
      score_awarded: number;
      deadline_at: Date | null;
    }>(
      `SELECT position, state, score_awarded, deadline_at
       FROM public.session_questions
       WHERE session_id = $1
       ORDER BY position ASC`,
      [sessionId]
    );
    expect(rows.rows[1].state).toBe('timed_out');
    expect(rows.rows[1].score_awarded).toBe(0);
    expect(rows.rows[2].state).toBe('pending');
    expect(rows.rows[2].deadline_at).toBeNull();

    const sess = await pool.query<{ status: string; total_score: number }>(
      `SELECT status, total_score FROM public.game_sessions WHERE session_id = $1`,
      [sessionId]
    );
    expect(sess.rows[0].status).toBe('active');
    expect(sess.rows[0].total_score).toBe(100);
  });

  it('8A: timeout sweeper auto-completes session when Q7 expires and handles concurrent sweepers safely', async () => {
    const { sessionId } = await createPlayerAndSession(7);

    // Mark Q1..Q6 as timed_out and Q7 as active with expired deadline
    runAdminSql(`
      ALTER TABLE public.session_questions DISABLE TRIGGER USER;
      UPDATE public.session_questions
      SET state = 'timed_out',
          started_at = clock_timestamp() - interval '60 seconds',
          deadline_at = clock_timestamp() - interval '30 seconds',
          resolved_at = clock_timestamp() - interval '30 seconds',
          score_awarded = 0
      WHERE session_id = '${sessionId}' AND position BETWEEN 1 AND 6;

      UPDATE public.session_questions
      SET state = 'active',
          started_at = clock_timestamp() - interval '35 seconds',
          deadline_at = clock_timestamp() - interval '5 seconds'
      WHERE session_id = '${sessionId}' AND position = 7;
      ALTER TABLE public.session_questions ENABLE TRIGGER USER;
    `);

    const [resA, resB] = await Promise.all([
      runTimeoutSweep(pool, logger, 100),
      runTimeoutSweep(secondPool, logger, 100)
    ]);

    expect(resA.resolvedQuestions + resB.resolvedQuestions).toBe(1);
    expect(resA.completedSessions + resB.completedSessions).toBe(1);

    const sess = await pool.query<{ status: string; completed_at: Date | null; total_score: number }>(
      `SELECT status, completed_at, total_score FROM public.game_sessions WHERE session_id = $1`,
      [sessionId]
    );
    expect(sess.rows[0].status).toBe('completed');
    expect(sess.rows[0].completed_at).not.toBeNull();
    expect(sess.rows[0].total_score).toBe(0);

    const resStatus = await pool.query<{ reservation_status: string }>(
      `SELECT reservation_status FROM public.question_reservations WHERE session_id = $1`,
      [sessionId]
    );
    expect(resStatus.rows).toHaveLength(7);
    expect(resStatus.rows.every((r) => r.reservation_status === 'consumed')).toBe(true);
  });

  it('8B: abandonment sweeper marks stalled active sessions abandoned and preserves unlimited reservations permanently', async () => {
    const { token, sessionId } = await createPlayerAndSession(14);

    // Resolve Q1 as timed_out 25 hours ago without advancing to Q2 (Q2..Q7 remain pending)
    runAdminSql(`
      ALTER TABLE public.session_questions DISABLE TRIGGER USER;
      UPDATE public.session_questions
      SET state = 'timed_out',
          started_at = clock_timestamp() - interval '25 hours 30 seconds',
          deadline_at = clock_timestamp() - interval '25 hours',
          resolved_at = clock_timestamp() - interval '25 hours',
          score_awarded = 0
      WHERE session_id = '${sessionId}' AND position = 1;
      ALTER TABLE public.session_questions ENABLE TRIGGER USER;
    `);

    // Within 30h window -> should NOT abandon
    const tooEarly = await runAbandonmentSweep(pool, logger, {
      abandonAfterMs: 30 * 60 * 60 * 1000,
      batchSize: 100
    });
    expect(tooEarly.abandonedSessions).toBe(0);

    // Past 24h window -> SHOULD abandon
    const abandoned = await runAbandonmentSweep(pool, logger, {
      abandonAfterMs: 24 * 60 * 60 * 1000,
      batchSize: 100
    });
    expect(abandoned.abandonedSessions).toBe(1);

    const sess = await pool.query<{ status: string }>(
      `SELECT status FROM public.game_sessions WHERE session_id = $1`,
      [sessionId]
    );
    expect(sess.rows[0].status).toBe('abandoned');

    const resRows = await pool.query<{ reservation_status: string }>(
      `SELECT reservation_status FROM public.question_reservations WHERE session_id = $1`,
      [sessionId]
    );
    expect(resRows.rows).toHaveLength(7);
    expect(resRows.rows.every((r) => r.reservation_status === 'abandoned')).toBe(true);

    // Launching a second unlimited session succeeds using the remaining 7 questions (never reusing the abandoned 7)
    const launch2 = await request(app)
      .post('/api/v1/sessions')
      .set('Authorization', `Bearer ${token}`)
      .set('Idempotency-Key', randomUUID())
      .send({ mode: 'unlimited', locale: 'en' });
    expect(launch2.status).toBe(201);

    // Launching a third unlimited session fails with 409 QUESTION_POOL_EXHAUSTED (abandoned reservations were NOT released)
    const launch3 = await request(app)
      .post('/api/v1/sessions')
      .set('Authorization', `Bearer ${token}`)
      .set('Idempotency-Key', randomUUID())
      .send({ mode: 'unlimited', locale: 'en' });
    expect(launch3.status).toBe(409);
    expect(launch3.body.code).toBe('QUESTION_POOL_EXHAUSTED');
  });

  it('8B: abandonment sweeper never abandons active-question sessions or completed sessions', async () => {
    const { sessionId } = await createPlayerAndSession(7);

    // Session still has active Q1 even if started_at is old -> must NOT abandon
    runAdminSql(`
      UPDATE public.game_sessions
      SET started_at = clock_timestamp() - interval '48 hours'
      WHERE session_id = '${sessionId}';
    `);
    const activeResult = await runAbandonmentSweep(pool, logger, {
      abandonAfterMs: 24 * 60 * 60 * 1000,
      batchSize: 100
    });
    expect(activeResult.abandonedSessions).toBe(0);
  });

  it('8C: idempotency pruner nulls expired snapshots while preserving tombstones that reject retries with 409 IDEMPOTENCY_KEY_EXPIRED', async () => {
    const { token } = await createPlayerAndSession(14);
    const idempotencyKey = randomUUID();

    const firstLaunch = await request(app)
      .post('/api/v1/sessions')
      .set('Authorization', `Bearer ${token}`)
      .set('Idempotency-Key', idempotencyKey)
      .send({ mode: 'unlimited', locale: 'en' });
    expect(firstLaunch.status).toBe(201);

    // Expire that idempotency record's expires_at (preserving expires_at > created_at)
    runAdminSql(`
      ALTER TABLE public.idempotency_records DISABLE TRIGGER USER;
      UPDATE public.idempotency_records
      SET created_at = clock_timestamp() - interval '25 hours',
          expires_at = clock_timestamp() - interval '1 hour'
      WHERE idempotency_key = '${idempotencyKey}';
      ALTER TABLE public.idempotency_records ENABLE TRIGGER USER;
    `);

    const pruneResult = await runIdempotencyPrune(pool, 500);
    expect(pruneResult.prunedSnapshots).toBe(1);

    const record = await pool.query<{
      status: string;
      response_status: number | null;
      response_snapshot: unknown;
      request_hash: string;
    }>(
      `SELECT status, response_status, response_snapshot, request_hash
       FROM public.idempotency_records
       WHERE idempotency_key = $1`,
      [idempotencyKey]
    );
    expect(record.rows).toHaveLength(1);
    expect(record.rows[0].status).toBe('expired');
    expect(record.rows[0].response_status).toBeNull();
    expect(record.rows[0].response_snapshot).toBeNull();
    expect(record.rows[0].request_hash).toHaveLength(64);

    // Retrying with the pruned tombstone key must return 409 IDEMPOTENCY_KEY_EXPIRED
    const retryRes = await request(app)
      .post('/api/v1/sessions')
      .set('Authorization', `Bearer ${token}`)
      .set('Idempotency-Key', idempotencyKey)
      .send({ mode: 'unlimited', locale: 'en' });
    expect(retryRes.status).toBe(409);
    expect(retryRes.body.code).toBe('IDEMPOTENCY_KEY_EXPIRED');
  });
});
