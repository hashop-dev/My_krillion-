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
  return `99999999-9999-9999-9999-${String(n).padStart(12, '0')}`;
}
function makeMId(n: number): string {
  return `aaaaaaaa-aaaa-aaaa-aaaa-${String(n).padStart(12, '0')}`;
}

describe.skipIf(!hasDbUrl)('M3B-5 integration & concurrency: current session, submissions, and auto-completion', () => {
  let pool: Pool;
  let env: AppEnv;
  const logger = createLogger({ NODE_ENV: 'test', LOG_LEVEL: 'silent' });
  const svDailyId = '22222222-2222-2222-2222-222222222230';
  const svUnlimId = '22222222-2222-2222-2222-222222222231';
  const dailyPuzzleId = '33333333-3333-3333-3333-333333333330';
  const puzzleDate = '2026-12-17';
  const entityMarsId = '55555555-5555-5555-5555-555555555531';

  beforeAll(() => {
    env = parseEnv({
      ...process.env,
      NODE_ENV: 'test',
      ANONYMOUS_PLAYER_RATE_LIMIT_MAX: '100'
    });
    pool = createDbPool(env, logger);
    truncateAllTables();

    // Seed 7 questions for daily + 7 more (8..14) for unlimited concurrency tests
    const allN = Array.from({ length: 14 }, (_, i) => i + 1);
    runAdminSql(`
      BEGIN;
      INSERT INTO public.score_versions (score_version_id, mode, version_number, status, tier_config)
      VALUES
        ('${svDailyId}', 'daily', 1, 'draft', '{"tiers":["RARE"]}'::jsonb),
        ('${svUnlimId}', 'unlimited', 1, 'draft', '{"tiers":["RARE"]}'::jsonb);

      INSERT INTO public.entities (entity_id, entity_type, canonical_label, locale, status)
      VALUES ('${entityMarsId}', 'planet', 'Mars', 'en', 'active');

      INSERT INTO public.accepted_aliases (entity_id, alias_text, normalized_alias, locale, alias_type, approval_status, approved_at)
      VALUES ('${entityMarsId}', 'The Red Planet', 'the red planet', 'en', 'nickname', 'approved', clock_timestamp());

      INSERT INTO public.questions (question_id, status, current_revision)
      VALUES ${allN.map((n) => `('${makeQId(n)}', 'approved', 1)`).join(',')};

      INSERT INTO public.question_revisions (question_id, revision, prompt, category, difficulty, locale, content_hash, approved_at)
      VALUES ${allN.map((n) => `('${makeQId(n)}', 1, 'Name the fourth planet Q${n}', 'science', 1, 'en', 'qh_${n}', clock_timestamp())`).join(',')};

      INSERT INTO public.question_answers (mapping_id, question_id, question_revision, entity_id, evidence, approval_status, approved_at)
      VALUES ${allN.map((n) => `('${makeMId(n)}', '${makeQId(n)}', 1, '${entityMarsId}', 'Mars is 4th planet', 'approved', clock_timestamp())`).join(',')};

      INSERT INTO public.rarity_scores (mapping_id, score_version_id, tier_code, points, rationale, source_kind)
      VALUES
        ${allN.map((n) => `('${makeMId(n)}', '${svDailyId}', 'RARE', 60, 'Daily score', 'editorial')`).join(',')},
        ${allN.map((n) => `('${makeMId(n)}', '${svUnlimId}', 'RARE', 25, 'Unlim score', 'editorial')`).join(',')};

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

  it('GET /current enforces ownership, never resets timer, and lazily resolves expired question 7 to completed', async () => {
    const app = createApp({ env, logger, pool });

    const p1 = await request(app).post('/api/v1/players/anonymous').send({});
    const p2 = await request(app).post('/api/v1/players/anonymous').send({});
    const t1 = p1.body.player_credential as string;
    const t2 = p2.body.player_credential as string;

    const launch = await request(app)
      .post('/api/v1/daily/sessions')
      .set('Authorization', `Bearer ${t1}`)
      .set('Idempotency-Key', randomUUID())
      .send({ date: puzzleDate });
    const sessionId = launch.body.session_id as string;

    // Wrong owner -> 404 SESSION_NOT_FOUND
    const unowned = await request(app)
      .get(`/api/v1/sessions/${sessionId}/current`)
      .set('Authorization', `Bearer ${t2}`);
    expect(unowned.status).toBe(404);
    expect(unowned.body.code).toBe('SESSION_NOT_FOUND');

    // Reload twice: deadline_at must stay identical
    const c1 = await request(app)
      .get(`/api/v1/sessions/${sessionId}/current`)
      .set('Authorization', `Bearer ${t1}`);
    const c2 = await request(app)
      .get(`/api/v1/sessions/${sessionId}/current`)
      .set('Authorization', `Bearer ${t1}`);
    expect(c1.status).toBe(200);
    expect(c1.body.deadline_at).toBe(launch.body.deadline_at);
    expect(c2.body.deadline_at).toBe(launch.body.deadline_at);
    expect(c1.body.retry_allowed).toBe(true);
    expect(JSON.stringify(c1.body)).not.toContain('Mars');
    expect(JSON.stringify(c1.body)).not.toContain('the red planet');

    // Insert a separate session whose Q1..6 are timed_out and Q7 is active with an expired deadline
    const expQ7SessionId = randomUUID();
    runAdminSql(`
      BEGIN;
      INSERT INTO public.game_sessions (session_id, player_id, mode, daily_puzzle_id, score_version_id, status, started_at)
      VALUES ('${expQ7SessionId}', '${p1.body.player_id}', 'daily', '${dailyPuzzleId}', '${svDailyId}', 'active', clock_timestamp() - interval '4 minutes');
      INSERT INTO public.session_questions (session_id, mode, daily_puzzle_id, position, question_id, question_revision, state, started_at, deadline_at, resolved_at, score_awarded)
      VALUES
        ${Array.from({ length: 6 }, (_, i) => `('${expQ7SessionId}', 'daily', '${dailyPuzzleId}', ${i + 1}, '${makeQId(i + 1)}', 1, 'timed_out', clock_timestamp() - interval '2 minutes', clock_timestamp() - interval '90 seconds', clock_timestamp() - interval '90 seconds', 0)`).join(',')},
        ('${expQ7SessionId}', 'daily', '${dailyPuzzleId}', 7, '${makeQId(7)}', 1, 'active', clock_timestamp() - interval '35 seconds', clock_timestamp() - interval '5 seconds', NULL, 0);
      COMMIT;
    `);

    const lazyCompleted = await request(app)
      .get(`/api/v1/sessions/${expQ7SessionId}/current`)
      .set('Authorization', `Bearer ${t1}`);
    expect(lazyCompleted.status).toBe(200);
    expect(lazyCompleted.body).toMatchObject({
      session_id: expQ7SessionId,
      status: 'completed',
      final_score: 0,
      score_version: 1,
      retry_allowed: false
    });
    expect(lazyCompleted.body.current_question).toBeUndefined();
    expect(lazyCompleted.body.outcomes).toHaveLength(7);
  });

  it('handles incorrect retries, NFKC/whitespace/alias matches, idempotency, late answers, position conflicts, and auto-completion on Q7', async () => {
    const app = createApp({ env, logger, pool });

    const p = await request(app).post('/api/v1/players/anonymous').send({});
    const token = p.body.player_credential as string;

    const launch = await request(app)
      .post('/api/v1/daily/sessions')
      .set('Authorization', `Bearer ${token}`)
      .set('Idempotency-Key', randomUUID())
      .send({ date: puzzleDate });
    const sessionId = launch.body.session_id as string;

    // 1. Validation errors (empty, >200, forged field, wrong position)
    const emptyRes = await request(app)
      .post(`/api/v1/sessions/${sessionId}/questions/1/submissions`)
      .set('Authorization', `Bearer ${token}`)
      .set('Idempotency-Key', randomUUID())
      .send({ answer: '   ' });
    expect(emptyRes.status).toBe(422);
    expect(emptyRes.body.code).toBe('ANSWER_REQUIRED');

    const tooLongRes = await request(app)
      .post(`/api/v1/sessions/${sessionId}/questions/1/submissions`)
      .set('Authorization', `Bearer ${token}`)
      .set('Idempotency-Key', randomUUID())
      .send({ answer: 'a'.repeat(201) });
    expect(tooLongRes.status).toBe(413);
    expect(tooLongRes.body.code).toBe('ANSWER_TOO_LONG');

    const forgedRes = await request(app)
      .post(`/api/v1/sessions/${sessionId}/questions/1/submissions`)
      .set('Authorization', `Bearer ${token}`)
      .set('Idempotency-Key', randomUUID())
      .send({ answer: 'Mars', score: 999 });
    expect(forgedRes.status).toBe(400);
    expect(forgedRes.body.code).toBe('INVALID_REQUEST');

    const wrongPos = await request(app)
      .post(`/api/v1/sessions/${sessionId}/questions/2/submissions`)
      .set('Authorization', `Bearer ${token}`)
      .set('Idempotency-Key', randomUUID())
      .send({ answer: 'Mars' });
    expect(wrongPos.status).toBe(409);
    expect(wrongPos.body.code).toBe('WRONG_QUESTION_POSITION');

    // 2. Incorrect submission -> 0 points, retry_allowed: true
    const incKey = randomUUID();
    const incRes = await request(app)
      .post(`/api/v1/sessions/${sessionId}/questions/1/submissions`)
      .set('Authorization', `Bearer ${token}`)
      .set('Idempotency-Key', incKey)
      .send({ answer: 'Pluto' });
    expect(incRes.status).toBe(200);
    expect(incRes.body).toMatchObject({
      outcome: 'incorrect',
      retry_allowed: true,
      score_awarded: 0,
      score_total: 0,
      question_state: 'active',
      deadline_at: launch.body.deadline_at
    });

    // 3. Idempotent replay of incorrect submission & key reuse with different answer
    const incReplay = await request(app)
      .post(`/api/v1/sessions/${sessionId}/questions/1/submissions`)
      .set('Authorization', `Bearer ${token}`)
      .set('Idempotency-Key', incKey)
      .send({ answer: 'Pluto' });
    expect(incReplay.status).toBe(200);
    expect(incReplay.body.submission_id).toBe(incRes.body.submission_id);

    const incReused = await request(app)
      .post(`/api/v1/sessions/${sessionId}/questions/1/submissions`)
      .set('Authorization', `Bearer ${token}`)
      .set('Idempotency-Key', incKey)
      .send({ answer: 'Venus' });
    expect(incReused.status).toBe(409);
    expect(incReused.body.code).toBe('IDEMPOTENCY_KEY_REUSED');

    // 4. Retry with NFKC + whitespace + case-insensitive canonical answer -> 60 pts
    const corKey = randomUUID();
    const corRes = await request(app)
      .post(`/api/v1/sessions/${sessionId}/questions/1/submissions`)
      .set('Authorization', `Bearer ${token}`)
      .set('Idempotency-Key', corKey)
      .send({ answer: '  \uFF2D\uFF41\uFF52\uFF53  ' });
    expect(corRes.status).toBe(200);
    expect(corRes.body).toMatchObject({
      outcome: 'correct',
      retry_allowed: false,
      score_awarded: 60,
      score_total: 60,
      question_state: 'correct',
      status: 'active'
    });

    // Resubmitting to already-resolved position 1 with new key -> 409 QUESTION_ALREADY_RESOLVED
    const alreadyRes = await request(app)
      .post(`/api/v1/sessions/${sessionId}/questions/1/submissions`)
      .set('Authorization', `Bearer ${token}`)
      .set('Idempotency-Key', randomUUID())
      .send({ answer: 'Mars' });
    expect(alreadyRes.status).toBe(409);
    expect(alreadyRes.body.code).toBe('QUESTION_ALREADY_RESOLVED');

    // 5. Simulate positions 2..6 progressing one by one (pending -> active -> timed_out) and position 7 active
    runAdminSql(`
      DO $$
      DECLARE pos integer;
      BEGIN
        FOR pos IN 2..6 LOOP
          UPDATE public.session_questions
          SET state = 'active',
              started_at = clock_timestamp() - interval '60 seconds',
              deadline_at = clock_timestamp() - interval '30 seconds'
          WHERE session_id = '${sessionId}' AND position = pos;

          UPDATE public.session_questions
          SET state = 'timed_out',
              resolved_at = clock_timestamp() - interval '30 seconds',
              score_awarded = 0
          WHERE session_id = '${sessionId}' AND position = pos;
        END LOOP;

        UPDATE public.session_questions
        SET state = 'active',
            started_at = clock_timestamp(),
            deadline_at = clock_timestamp() + interval '30 seconds'
        WHERE session_id = '${sessionId}' AND position = 7;
      END $$;
    `);

    // 6. Submit approved alias on Q7 -> triggers automatic completion!
    const q7Res = await request(app)
      .post(`/api/v1/sessions/${sessionId}/questions/7/submissions`)
      .set('Authorization', `Bearer ${token}`)
      .set('Idempotency-Key', randomUUID())
      .send({ answer: '  The   RED   Planet ' });
    expect(q7Res.status).toBe(200);
    expect(q7Res.body).toMatchObject({
      outcome: 'correct',
      retry_allowed: false,
      score_awarded: 60,
      score_total: 120,
      question_state: 'correct',
      session_id: sessionId,
      status: 'completed',
      final_score: 120,
      score_version: 1
    });
    expect(typeof q7Res.body.completed_at).toBe('string');
    expect(q7Res.body.outcomes).toEqual([
      { position: 1, outcome: 'correct', score_awarded: 60, score_total: 60 },
      { position: 2, outcome: 'timed_out', score_awarded: 0, score_total: 60 },
      { position: 3, outcome: 'timed_out', score_awarded: 0, score_total: 60 },
      { position: 4, outcome: 'timed_out', score_awarded: 0, score_total: 60 },
      { position: 5, outcome: 'timed_out', score_awarded: 0, score_total: 60 },
      { position: 6, outcome: 'timed_out', score_awarded: 0, score_total: 60 },
      { position: 7, outcome: 'correct', score_awarded: 60, score_total: 120 }
    ]);

    // 7. Subsequent submission to completed session -> 409 SESSION_NOT_ACTIVE
    const afterComplete = await request(app)
      .post(`/api/v1/sessions/${sessionId}/questions/7/submissions`)
      .set('Authorization', `Bearer ${token}`)
      .set('Idempotency-Key', randomUUID())
      .send({ answer: 'Mars' });
    expect(afterComplete.status).toBe(409);
    expect(afterComplete.body.code).toBe('SESSION_NOT_ACTIVE');

    // 8. Correct answer arriving after deadline -> outcome: 'late', 0 points
    const launch2 = await request(app)
      .post('/api/v1/daily/sessions')
      .set('Authorization', `Bearer ${token}`)
      .set('Idempotency-Key', randomUUID())
      .send({ date: puzzleDate });
    const s2Id = launch2.body.session_id as string;

    runAdminSql(`
      UPDATE public.session_questions
      SET state = 'active'
      WHERE session_id = '${s2Id}' AND position = 1;
    `);
    // Bypass guard_session_questions_update? No—guard blocks changing started_at/deadline_at once active!
    // Instead, create a session whose position 1 started 31 seconds ago via admin SQL or test by updating before active—
    // Actually we can update game_sessions/session_questions? No, let's test expired deadline cleanly via a 31s-old row inserted as admin!
    const lateSessId = randomUUID();
    runAdminSql(`
      BEGIN;
      INSERT INTO public.game_sessions (session_id, player_id, mode, daily_puzzle_id, score_version_id, status, started_at)
      VALUES ('${lateSessId}', '${p.body.player_id}', 'daily', '${dailyPuzzleId}', '${svDailyId}', 'active', clock_timestamp() - interval '31 seconds');
      INSERT INTO public.session_questions (session_id, mode, daily_puzzle_id, position, question_id, question_revision, state, started_at, deadline_at)
      VALUES
        ('${lateSessId}', 'daily', '${dailyPuzzleId}', 1, '${makeQId(1)}', 1, 'active', clock_timestamp() - interval '31 seconds', clock_timestamp() - interval '1 second'),
        ${Array.from({ length: 6 }, (_, i) => `('${lateSessId}', 'daily', '${dailyPuzzleId}', ${i + 2}, '${makeQId(i + 2)}', 1, 'pending', NULL, NULL)`).join(',')};
      COMMIT;
    `);

    const lateRes = await request(app)
      .post(`/api/v1/sessions/${lateSessId}/questions/1/submissions`)
      .set('Authorization', `Bearer ${token}`)
      .set('Idempotency-Key', randomUUID())
      .send({ answer: 'Mars' });
    expect(lateRes.status).toBe(200);
    expect(lateRes.body).toMatchObject({
      outcome: 'late',
      retry_allowed: false,
      score_awarded: 0,
      score_total: 0,
      question_state: 'timed_out',
      status: 'active'
    });
  });

  it('handles concurrent correct and concurrent incorrect submissions safely across independent DB pools', async () => {
    const poolA = createDbPool(env, logger);
    const poolB = createDbPool(env, logger);

    try {
      const appA = createApp({ env, logger, pool: poolA });
      const appB = createApp({ env, logger, pool: poolB });

      const p = await request(appA).post('/api/v1/players/anonymous').send({});
      const token = p.body.player_credential as string;

      // Launch unlimited session (uses svUnlimId = 25 points per question)
      const launch = await request(appA)
        .post('/api/v1/sessions')
        .set('Authorization', `Bearer ${token}`)
        .set('Idempotency-Key', randomUUID())
        .send({ mode: 'unlimited' });
      expect(launch.status).toBe(201);
      const sessionId = launch.body.session_id as string;

      // 1. Two simultaneous incorrect submissions across independent DB pools
      const [inc1, inc2] = await Promise.all([
        request(appA)
          .post(`/api/v1/sessions/${sessionId}/questions/1/submissions`)
          .set('Authorization', `Bearer ${token}`)
          .set('Idempotency-Key', randomUUID())
          .send({ answer: 'Pluto' }),
        request(appB)
          .post(`/api/v1/sessions/${sessionId}/questions/1/submissions`)
          .set('Authorization', `Bearer ${token}`)
          .set('Idempotency-Key', randomUUID())
          .send({ answer: 'Saturn' })
      ]);

      expect(inc1.status).toBe(200);
      expect(inc2.status).toBe(200);
      expect(inc1.body.outcome).toBe('incorrect');
      expect(inc2.body.outcome).toBe('incorrect');
      expect(inc1.body.deadline_at).toBe(launch.body.deadline_at);
      expect(inc2.body.deadline_at).toBe(launch.body.deadline_at);

      // 2. Two simultaneous correct submissions with distinct Idempotency-Keys across independent DB pools
      const [cor1, cor2] = await Promise.all([
        request(appA)
          .post(`/api/v1/sessions/${sessionId}/questions/1/submissions`)
          .set('Authorization', `Bearer ${token}`)
          .set('Idempotency-Key', randomUUID())
          .send({ answer: 'Mars' }),
        request(appB)
          .post(`/api/v1/sessions/${sessionId}/questions/1/submissions`)
          .set('Authorization', `Bearer ${token}`)
          .set('Idempotency-Key', randomUUID())
          .send({ answer: 'The Red Planet' })
      ]);

      const statuses = [cor1.status, cor2.status].sort();
      expect(statuses).toEqual([200, 409]);

      const winner = cor1.status === 200 ? cor1 : cor2;
      const loser = cor1.status === 409 ? cor1 : cor2;
      expect(winner.body).toMatchObject({
        outcome: 'correct',
        score_awarded: 25,
        score_total: 25,
        question_state: 'correct'
      });
      expect(loser.body.code).toBe('QUESTION_ALREADY_RESOLVED');

      // Verify exact once score award in DB
      const sessRow = await pool.query<{ total_score: number }>(
        'SELECT total_score FROM public.game_sessions WHERE session_id = $1',
        [sessionId]
      );
      expect(sessRow.rows[0]?.total_score).toBe(25);
    } finally {
      await Promise.all([closeDbPool(poolA), closeDbPool(poolB)]);
    }
  });
});
