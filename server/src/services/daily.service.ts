import type { Pool } from 'pg';
import type { Logger } from 'pino';
import { withTransaction } from '../db/transaction.js';
import { AppError } from '../errors/appError.js';
import {
  findPublishedDailyPuzzleByDate,
  findPublishedDailyQuestions,
  insertDailySessionAndQuestions,
  type DailyPublicQuestionRow
} from '../repositories/daily.repo.js';
import { claimIdempotencyKey, completeIdempotencyKey } from '../repositories/idempotency.repo.js';

export interface DailyChallengeResponse {
  puzzle_date: string;
  status: 'published';
  rules_version: string;
  total_questions: 7;
  timer_seconds: 30;
  items: DailyPublicQuestionRow[];
  score_version_label: string;
}

export interface DailySessionCreatedResponse {
  session_id: string;
  mode: 'daily';
  puzzle_date: string;
  daily_puzzle_id: string;
  status: 'active';
  position: 1;
  total_questions: 7;
  score: 0;
  score_version: number;
  server_time: string;
  deadline_at: string;
  current_question: DailyPublicQuestionRow;
}

export async function getPublishedDailyChallenge(params: {
  pool: Pool;
  utcDate: string | null;
}): Promise<DailyChallengeResponse> {
  const puzzle = await findPublishedDailyPuzzleByDate(params.pool, params.utcDate);
  if (!puzzle) {
    throw new AppError({
      statusCode: 404,
      code: 'DAILY_CHALLENGE_UNAVAILABLE',
      message: 'No published daily puzzle is available for the requested UTC date'
    });
  }

  const items = await findPublishedDailyQuestions(params.pool, puzzle.daily_puzzle_id);
  if (items.length !== 7) {
    throw new AppError({
      statusCode: 503,
      code: 'SERVICE_UNAVAILABLE',
      message: 'Daily puzzle configuration is incomplete'
    });
  }

  return {
    puzzle_date: puzzle.puzzle_date,
    status: 'published',
    rules_version: puzzle.rules_version,
    total_questions: 7,
    timer_seconds: 30,
    items,
    score_version_label: `v${puzzle.score_version_number}`
  };
}

export async function createDailySession(params: {
  pool: Pool;
  logger: Logger;
  playerId: string;
  idempotencyKey: string;
  requestHash: string;
  idempotencyTtlHours: number;
  utcDate: string | null;
}): Promise<{ statusCode: number; body: Record<string, unknown> }> {
  return withTransaction(
    params.pool,
    async (client) => {
      const claim = await claimIdempotencyKey(client, {
        playerId: params.playerId,
        operation: 'daily_session_create',
        idempotencyKey: params.idempotencyKey,
        requestHash: params.requestHash,
        ttlHours: params.idempotencyTtlHours
      });

      if (claim.action === 'REPLAY') {
        return {
          statusCode: claim.response_status ?? 201,
          body: claim.response_snapshot ?? {}
        };
      }

      if (claim.action === 'REUSED') {
        throw new AppError({
          statusCode: 409,
          code: 'IDEMPOTENCY_KEY_REUSED',
          message: 'Idempotency key was already used with a different request payload'
        });
      }

      if (claim.action === 'EXPIRED') {
        throw new AppError({
          statusCode: 409,
          code: 'IDEMPOTENCY_KEY_EXPIRED',
          message: 'Idempotency key has expired; generate a new Idempotency-Key'
        });
      }

      const puzzle = await findPublishedDailyPuzzleByDate(client, params.utcDate);
      if (!puzzle) {
        throw new AppError({
          statusCode: 404,
          code: 'DAILY_CHALLENGE_UNAVAILABLE',
          message: 'No published daily puzzle is available for the requested UTC date'
        });
      }

      const created = await insertDailySessionAndQuestions(client, {
        playerId: params.playerId,
        dailyPuzzleId: puzzle.daily_puzzle_id,
        scoreVersionId: puzzle.score_version_id
      });

      const responseBody: DailySessionCreatedResponse = {
        session_id: created.session_id,
        mode: 'daily',
        puzzle_date: puzzle.puzzle_date,
        daily_puzzle_id: puzzle.daily_puzzle_id,
        status: 'active',
        position: 1,
        total_questions: 7,
        score: 0,
        score_version: puzzle.score_version_number,
        server_time: created.server_time.toISOString(),
        deadline_at: created.deadline_at.toISOString(),
        current_question: {
          position: created.position,
          question_id: created.question_id,
          revision: created.revision,
          prompt: created.prompt,
          category: created.category
        }
      };

      await completeIdempotencyKey(client, {
        recordId: claim.idempotency_record_id,
        responseStatus: 201,
        responseSnapshot: responseBody as unknown as Record<string, unknown>,
        resourceId: created.session_id
      });

      return {
        statusCode: 201,
        body: responseBody as unknown as Record<string, unknown>
      };
    },
    params.logger
  );
}
