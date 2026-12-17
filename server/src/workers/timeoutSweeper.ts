import type { Logger } from 'pino';
import type { Pool } from 'pg';
import { withTransaction } from '../db/transaction.js';
import {
  lockSessionQuestionsForUpdate,
  markQuestionTimedOut,
  sampleDbClockTimestamp
} from '../repositories/session.repo.js';
import {
  findExpiredActiveSessionIds,
  lockSessionsByIdsSkipLocked
} from '../repositories/sweeper.repo.js';
import { completeSession } from '../services/session.service.js';

export interface TimeoutSweepResult {
  scannedSessions: number;
  resolvedQuestions: number;
  completedSessions: number;
}

/**
 * Finds expired active session questions using PostgreSQL clock_timestamp(),
 * locks parent game_sessions first (FOR UPDATE SKIP LOCKED, ascending session_id),
 * locks session_questions in ascending position order, rechecks state and deadline,
 * resolves expired questions as timed_out (0 points), and auto-completes position 7.
 */
export async function runTimeoutSweep(
  pool: Pool,
  logger: Logger,
  batchSize = 100
): Promise<TimeoutSweepResult> {
  const candidateIds = await findExpiredActiveSessionIds(pool, batchSize);
  if (candidateIds.length === 0) {
    return {
      scannedSessions: 0,
      resolvedQuestions: 0,
      completedSessions: 0
    };
  }

  return withTransaction(
    pool,
    async (client) => {
      const lockedSessions = await lockSessionsByIdsSkipLocked(client, candidateIds);
      let resolvedQuestions = 0;
      let completedSessions = 0;

      for (const session of lockedSessions) {
        if (session.status !== 'active') {
          continue;
        }

        const questions = await lockSessionQuestionsForUpdate(client, session.session_id);
        const dbNow = await sampleDbClockTimestamp(client);

        const activeQuestion = questions.find((q) => q.state === 'active');
        if (!activeQuestion || !activeQuestion.deadline_at) {
          continue;
        }

        if (activeQuestion.deadline_at.getTime() > dbNow.getTime()) {
          continue;
        }

        await markQuestionTimedOut(client, {
          sessionQuestionId: activeQuestion.session_question_id,
          resolvedAt: dbNow
        });

        activeQuestion.state = 'timed_out';
        activeQuestion.resolved_at = dbNow;
        activeQuestion.score_awarded = 0;
        resolvedQuestions += 1;

        if (activeQuestion.position === 7) {
          await completeSession(client, {
            session,
            questions,
            completedAt: dbNow
          });
          completedSessions += 1;
        }
      }

      return {
        scannedSessions: candidateIds.length,
        resolvedQuestions,
        completedSessions
      };
    },
    logger
  );
}
