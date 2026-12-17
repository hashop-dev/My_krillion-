import type { Logger } from 'pino';
import type { Pool } from 'pg';
import { withTransaction } from '../db/transaction.js';
import { lockSessionQuestionsForUpdate } from '../repositories/session.repo.js';
import {
  findAbandonmentCandidateSessionIds,
  isSessionAbandonmentEligible,
  lockSessionsByIdsSkipLocked,
  markSessionAbandoned,
  markUnlimitedReservationsAbandoned
} from '../repositories/sweeper.repo.js';

export interface AbandonmentSweepResult {
  scannedSessions: number;
  abandonedSessions: number;
}

export interface AbandonmentSweepOptions {
  abandonAfterMs: number;
  batchSize?: number;
}

/**
 * Finds inactive active sessions past SESSION_ABANDON_AFTER using PostgreSQL clock_timestamp(),
 * locks game_sessions first (FOR UPDATE SKIP LOCKED, ascending session_id) then session_questions
 * in ascending position order, rechecks eligibility, marks sessions abandoned, and marks
 * unlimited question_reservations as abandoned without ever releasing them.
 */
export async function runAbandonmentSweep(
  pool: Pool,
  logger: Logger,
  options: AbandonmentSweepOptions
): Promise<AbandonmentSweepResult> {
  const batchSize = options.batchSize ?? 100;
  const candidateIds = await findAbandonmentCandidateSessionIds(
    pool,
    options.abandonAfterMs,
    batchSize
  );

  if (candidateIds.length === 0) {
    return {
      scannedSessions: 0,
      abandonedSessions: 0
    };
  }

  return withTransaction(
    pool,
    async (client) => {
      const lockedSessions = await lockSessionsByIdsSkipLocked(client, candidateIds);
      let abandonedSessions = 0;

      for (const session of lockedSessions) {
        if (session.status !== 'active') {
          continue;
        }

        await lockSessionQuestionsForUpdate(client, session.session_id);

        const eligible = await isSessionAbandonmentEligible(
          client,
          session.session_id,
          options.abandonAfterMs
        );
        if (!eligible) {
          continue;
        }

        await markSessionAbandoned(client, session.session_id);
        if (session.mode === 'unlimited') {
          await markUnlimitedReservationsAbandoned(client, session.session_id);
        }

        abandonedSessions += 1;
      }

      return {
        scannedSessions: candidateIds.length,
        abandonedSessions
      };
    },
    logger
  );
}
