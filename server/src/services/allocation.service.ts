import type { Pool } from 'pg';
import type { Logger } from 'pino';
import { acquireTransactionAdvisoryLock, withTransaction } from '../db/transaction.js';
import { AppError } from '../errors/appError.js';
import {
  findActiveUnlimitedScoreVersion,
  insertUnlimitedSessionReservationsAndQuestions,
  selectAndLockEligibleUnlimitedQuestions
} from '../repositories/allocation.repo.js';
import { claimIdempotencyKey, completeIdempotencyKey } from '../repositories/idempotency.repo.js';

export const UNLIMITED_ALLOCATOR_ADVISORY_LOCK_KEY = '42001001';
export const REQUIRED_UNLIMITED_QUESTIONS = 7;

export interface UnlimitedSessionCreatedResponse {
  session_id: string;
  mode: 'unlimited';
  status: 'active';
  position: 1;
  total_questions: 7;
  score: 0;
  score_version: number;
  server_time: string;
  deadline_at: string;
  current_question: {
    question_id: string;
    revision: number;
    prompt: string;
    category: string;
    position: number;
  };
}

export async function createUnlimitedSession(params: {
  pool: Pool;
  logger: Logger;
  playerId: string;
  locale: string;
  idempotencyKey: string;
  requestHash: string;
  idempotencyTtlHours: number;
}): Promise<{ statusCode: number; body: Record<string, unknown> }> {
  return withTransaction(
    params.pool,
    async (client) => {
      const claim = await claimIdempotencyKey(client, {
        playerId: params.playerId,
        operation: 'unlimited_session_create',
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

      // Serialize unlimited allocation before counting/selecting candidates
      await acquireTransactionAdvisoryLock(client, UNLIMITED_ALLOCATOR_ADVISORY_LOCK_KEY);

      const scoreVersion = await findActiveUnlimitedScoreVersion(client);
      if (!scoreVersion) {
        throw new AppError({
          statusCode: 503,
          code: 'SERVICE_UNAVAILABLE',
          message: 'No active unlimited score version is configured'
        });
      }

      const candidates = await selectAndLockEligibleUnlimitedQuestions(client, {
        locale: params.locale,
        scoreVersionId: scoreVersion.score_version_id,
        limit: REQUIRED_UNLIMITED_QUESTIONS
      });

      if (candidates.length < REQUIRED_UNLIMITED_QUESTIONS) {
        throw new AppError({
          statusCode: 409,
          code: 'QUESTION_POOL_EXHAUSTED',
          message: 'Fewer than seven eligible unlimited questions are available',
          details: {
            required_count: REQUIRED_UNLIMITED_QUESTIONS,
            available_count: candidates.length
          }
        });
      }

      const firstCandidate = candidates[0]!;
      const created = await insertUnlimitedSessionReservationsAndQuestions(client, {
        playerId: params.playerId,
        scoreVersionId: scoreVersion.score_version_id,
        questionIds: candidates.map((c) => c.question_id),
        questionRevisions: candidates.map((c) => c.question_revision)
      });

      const responseBody: UnlimitedSessionCreatedResponse = {
        session_id: created.session_id,
        mode: 'unlimited',
        status: 'active',
        position: 1,
        total_questions: 7,
        score: 0,
        score_version: scoreVersion.version_number,
        server_time: created.server_time.toISOString(),
        deadline_at: created.deadline_at.toISOString(),
        current_question: {
          question_id: firstCandidate.question_id,
          revision: firstCandidate.question_revision,
          prompt: firstCandidate.prompt,
          category: firstCandidate.category,
          position: 1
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
