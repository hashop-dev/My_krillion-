import { randomUUID } from 'node:crypto';
import type { Pool, PoolClient } from 'pg';
import type { Logger } from 'pino';
import { withTransaction } from '../db/transaction.js';
import { AppError } from '../errors/appError.js';
import { findApprovedAnswerCandidates } from '../repositories/answer.repo.js';
import { claimIdempotencyKey, completeIdempotencyKey } from '../repositories/idempotency.repo.js';
import {
  activatePendingSessionQuestion,
  findScoreVersionNumber,
  lockSessionForUpdate,
  lockSessionQuestionsForUpdate,
  markQuestionCorrect,
  markQuestionTimedOut,
  markSessionCompleted,
  markUnlimitedReservationsConsumed,
  sampleDbClockTimestamp,
  updateSessionTotalScore,
  type LockedGameSessionRow,
  type LockedSessionQuestionRow
} from '../repositories/session.repo.js';
import {
  findSubmissionByIdempotencyKey,
  insertSubmission
} from '../repositories/submission.repo.js';
import { findExactAnswerMatch, validateAndNormalizeAnswer } from './validation.service.js';

export interface CompletionOutcomeEntry {
  position: number;
  outcome: 'correct' | 'timed_out';
  score_awarded: number;
  score_total: number;
}

export interface SessionCompletionDto {
  session_id: string;
  status: 'completed';
  completed_at: string;
  final_score: number;
  score_version: number;
  outcomes: CompletionOutcomeEntry[];
}

export function buildCompletionOutcomes(questions: LockedSessionQuestionRow[]): {
  finalScore: number;
  outcomes: CompletionOutcomeEntry[];
} {
  let runningTotal = 0;
  const outcomes: CompletionOutcomeEntry[] = questions.map((q) => {
    if (q.state !== 'correct' && q.state !== 'timed_out') {
      throw new AppError({
        statusCode: 409,
        code: 'SESSION_NOT_READY',
        message: 'Cannot complete session while unresolved questions remain'
      });
    }
    runningTotal += q.score_awarded;
    return {
      position: q.position,
      outcome: q.state,
      score_awarded: q.score_awarded,
      score_total: runningTotal
    };
  });

  return {
    finalScore: runningTotal,
    outcomes
  };
}

/**
 * Shared automatic completion helper used across all completion paths
 * (POST /submissions, GET /current, POST /advance, and background timeout sweeper).
 */
export async function completeSession(
  client: PoolClient,
  params: {
    session: LockedGameSessionRow;
    questions: LockedSessionQuestionRow[];
    completedAt: Date;
  }
): Promise<SessionCompletionDto> {
  const { finalScore, outcomes } = buildCompletionOutcomes(params.questions);

  if (params.session.status !== 'completed') {
    await markSessionCompleted(client, {
      sessionId: params.session.session_id,
      completedAt: params.completedAt,
      finalScore
    });

    if (params.session.mode === 'unlimited') {
      await markUnlimitedReservationsConsumed(client, params.session.session_id);
    }
  }

  const scoreVersion = await findScoreVersionNumber(client, params.session.score_version_id);

  return {
    session_id: params.session.session_id,
    status: 'completed',
    completed_at: (params.session.completed_at ?? params.completedAt).toISOString(),
    final_score: finalScore,
    score_version: scoreVersion,
    outcomes
  };
}

export interface CurrentSessionResponse {
  session_id: string;
  mode: 'unlimited' | 'daily';
  status: 'active' | 'completed' | 'abandoned';
  position: number;
  total_questions: 7;
  score: number;
  server_time: string;
  current_question?: {
    question_id: string;
    revision: number;
    prompt: string;
    category: string;
    position: number;
  };
  question_state?: 'active' | 'correct' | 'timed_out';
  deadline_at?: string;
  retry_allowed: boolean;
  completed_at?: string;
  final_score?: number;
  score_version?: number;
  outcomes?: CompletionOutcomeEntry[];
}

export async function getCurrentSession(params: {
  pool: Pool;
  logger: Logger;
  sessionId: string;
  playerId: string;
}): Promise<CurrentSessionResponse> {
  return withTransaction(
    params.pool,
    async (client) => {
      const session = await lockSessionForUpdate(client, params.sessionId);
      if (!session || session.player_id !== params.playerId) {
        throw new AppError({
          statusCode: 404,
          code: 'SESSION_NOT_FOUND',
          message: 'Session not found'
        });
      }

      const questions = await lockSessionQuestionsForUpdate(client, session.session_id);
      const nowTs = await sampleDbClockTimestamp(client);

      if (session.status === 'completed') {
        const completed = await completeSession(client, {
          session,
          questions,
          completedAt: session.completed_at ?? nowTs
        });
        return {
          session_id: session.session_id,
          mode: session.mode,
          status: 'completed',
          position: 7,
          total_questions: 7,
          score: completed.final_score,
          server_time: nowTs.toISOString(),
          retry_allowed: false,
          completed_at: completed.completed_at,
          final_score: completed.final_score,
          score_version: completed.score_version,
          outcomes: completed.outcomes
        };
      }

      const nonPending = questions.filter((q) => q.state !== 'pending');
      const activeQ = questions.find((q) => q.state === 'active');
      const currentQ = activeQ ?? nonPending[nonPending.length - 1] ?? questions[0]!;

      if (session.status === 'abandoned') {
        return {
          session_id: session.session_id,
          mode: session.mode,
          status: 'abandoned',
          position: currentQ.position,
          total_questions: 7,
          score: session.total_score,
          server_time: nowTs.toISOString(),
          retry_allowed: false
        };
      }

      // Lazy timeout resolution when active question has passed deadline_at
      if (activeQ && activeQ.deadline_at && nowTs.getTime() >= activeQ.deadline_at.getTime()) {
        await markQuestionTimedOut(client, {
          sessionQuestionId: activeQ.session_question_id,
          resolvedAt: nowTs
        });
        activeQ.state = 'timed_out';
        activeQ.resolved_at = nowTs;
        activeQ.score_awarded = 0;

        if (activeQ.position === 7) {
          const completed = await completeSession(client, {
            session,
            questions,
            completedAt: nowTs
          });
          return {
            session_id: session.session_id,
            mode: session.mode,
            status: 'completed',
            position: 7,
            total_questions: 7,
            score: completed.final_score,
            server_time: nowTs.toISOString(),
            retry_allowed: false,
            completed_at: completed.completed_at,
            final_score: completed.final_score,
            score_version: completed.score_version,
            outcomes: completed.outcomes
          };
        }
      }

      const resolvedState =
        currentQ.state === 'pending' ? 'active' : currentQ.state;

      return {
        session_id: session.session_id,
        mode: session.mode,
        status: 'active',
        position: currentQ.position,
        total_questions: 7,
        score: session.total_score,
        server_time: nowTs.toISOString(),
        current_question: {
          question_id: currentQ.question_id,
          revision: currentQ.question_revision,
          prompt: currentQ.prompt,
          category: currentQ.category,
          position: currentQ.position
        },
        question_state: resolvedState,
        ...(currentQ.deadline_at ? { deadline_at: currentQ.deadline_at.toISOString() } : {}),
        retry_allowed: currentQ.state === 'active'
      };
    },
    params.logger
  );
}

export async function submitAnswer(params: {
  pool: Pool;
  logger: Logger;
  sessionId: string;
  playerId: string;
  position: number;
  idempotencyKey: string;
  requestHash: string;
  rawAnswer: string;
  maxAnswerCodePoints: number;
}): Promise<{ statusCode: number; body: Record<string, unknown> }> {
  const normalizedAnswer = validateAndNormalizeAnswer(
    params.rawAnswer,
    params.maxAnswerCodePoints
  );

  return withTransaction(
    params.pool,
    async (client) => {
      // Deterministic lock order: game_sessions first, then session_questions ascending
      const session = await lockSessionForUpdate(client, params.sessionId);
      if (!session || session.player_id !== params.playerId) {
        throw new AppError({
          statusCode: 404,
          code: 'SESSION_NOT_FOUND',
          message: 'Session not found'
        });
      }

      const questions = await lockSessionQuestionsForUpdate(client, session.session_id);
      const targetQ = questions.find((q) => q.position === params.position);
      if (!targetQ) {
        throw new AppError({
          statusCode: 409,
          code: 'WRONG_QUESTION_POSITION',
          message: 'Invalid question position'
        });
      }

      // 1. Check submission idempotency FIRST under lock
      const existingSub = await findSubmissionByIdempotencyKey(client, {
        sessionQuestionId: targetQ.session_question_id,
        idempotencyKey: params.idempotencyKey
      });

      if (existingSub) {
        if (existingSub.request_hash !== params.requestHash) {
          throw new AppError({
            statusCode: 409,
            code: 'IDEMPOTENCY_KEY_REUSED',
            message: 'Idempotency key was already used with a different request payload'
          });
        }
        return {
          statusCode: 200,
          body: existingSub.response_snapshot
        };
      }

      // 2. Verify session and question position/state
      if (session.status !== 'active') {
        throw new AppError({
          statusCode: 409,
          code: 'SESSION_NOT_ACTIVE',
          message: 'Session is not active'
        });
      }

      const nonPending = questions.filter((q) => q.state !== 'pending');
      const activeQ = questions.find((q) => q.state === 'active');
      const currentQ = activeQ ?? nonPending[nonPending.length - 1];

      if (targetQ.state === 'pending' || !currentQ || targetQ.position !== currentQ.position) {
        throw new AppError({
          statusCode: 409,
          code: 'WRONG_QUESTION_POSITION',
          message: 'Submitted position is not the current question position'
        });
      }

      if (targetQ.state === 'correct') {
        throw new AppError({
          statusCode: 409,
          code: 'QUESTION_ALREADY_RESOLVED',
          message: 'Question has already been answered correctly'
        });
      }

      // 3. Sample PostgreSQL wall-clock time AFTER lock acquisition, BEFORE answer matching
      const nowTs = await sampleDbClockTimestamp(client);
      const submissionId = randomUUID();
      const deadlineIso = targetQ.deadline_at ? targetQ.deadline_at.toISOString() : '';

      // 4. Late / timed-out branch (deadline checked before answer matching)
      if (
        targetQ.state === 'timed_out' ||
        (targetQ.state === 'active' &&
          targetQ.deadline_at &&
          nowTs.getTime() >= targetQ.deadline_at.getTime())
      ) {
        if (targetQ.state === 'active') {
          await markQuestionTimedOut(client, {
            sessionQuestionId: targetQ.session_question_id,
            resolvedAt: nowTs
          });
          targetQ.state = 'timed_out';
          targetQ.resolved_at = nowTs;
          targetQ.score_awarded = 0;
        }

        let completion: SessionCompletionDto | null = null;
        if (targetQ.position === 7) {
          completion = await completeSession(client, {
            session,
            questions,
            completedAt: nowTs
          });
        }

        const lateResponse: Record<string, unknown> = {
          submission_id: submissionId,
          outcome: 'late',
          retry_allowed: false,
          score_awarded: 0,
          score_total: completion ? completion.final_score : session.total_score,
          question_state: 'timed_out',
          deadline_at: deadlineIso,
          server_time: nowTs.toISOString(),
          message: 'Time expired before submission was received',
          status: completion ? 'completed' : 'active',
          ...(completion
            ? {
                session_id: completion.session_id,
                completed_at: completion.completed_at,
                final_score: completion.final_score,
                score_version: completion.score_version,
                outcomes: completion.outcomes
              }
            : {})
        };

        await insertSubmission(client, {
          submissionId,
          sessionQuestionId: targetQ.session_question_id,
          idempotencyKey: params.idempotencyKey,
          requestHash: params.requestHash,
          rawAnswer: params.rawAnswer,
          normalizedAnswer,
          outcome: 'late',
          matchedMappingId: null,
          pointsAwarded: 0,
          receivedAt: nowTs,
          responseSnapshot: lateResponse
        });

        return { statusCode: 200, body: lateResponse };
      }

      // 5. Active before deadline: validate against canonical answers & approved aliases
      const candidates = await findApprovedAnswerCandidates(client, {
        questionId: targetQ.question_id,
        questionRevision: targetQ.question_revision,
        scoreVersionId: session.score_version_id,
        locale: targetQ.locale
      });

      const match = findExactAnswerMatch(normalizedAnswer, candidates);

      if (!match) {
        const incorrectResponse: Record<string, unknown> = {
          submission_id: submissionId,
          outcome: 'incorrect',
          retry_allowed: true,
          score_awarded: 0,
          score_total: session.total_score,
          question_state: 'active',
          deadline_at: deadlineIso,
          server_time: nowTs.toISOString(),
          message: 'Incorrect answer; try again',
          status: 'active'
        };

        await insertSubmission(client, {
          submissionId,
          sessionQuestionId: targetQ.session_question_id,
          idempotencyKey: params.idempotencyKey,
          requestHash: params.requestHash,
          rawAnswer: params.rawAnswer,
          normalizedAnswer,
          outcome: 'incorrect',
          matchedMappingId: null,
          pointsAwarded: 0,
          receivedAt: nowTs,
          responseSnapshot: incorrectResponse
        });

        return { statusCode: 200, body: incorrectResponse };
      }

      // 6. Correct match: update question, session total, auto-complete if position 7, and insert winning submission
      const pointsAwarded = match.points;
      const newTotalScore = session.total_score + pointsAwarded;

      await markQuestionCorrect(client, {
        sessionQuestionId: targetQ.session_question_id,
        resolvedAt: nowTs,
        scoreAwarded: pointsAwarded,
        winningSubmissionId: submissionId
      });

      targetQ.state = 'correct';
      targetQ.resolved_at = nowTs;
      targetQ.score_awarded = pointsAwarded;
      targetQ.winning_submission_id = submissionId;

      await updateSessionTotalScore(client, {
        sessionId: session.session_id,
        totalScore: newTotalScore
      });

      let completion: SessionCompletionDto | null = null;
      if (targetQ.position === 7) {
        completion = await completeSession(client, {
          session,
          questions,
          completedAt: nowTs
        });
      }

      const correctResponse: Record<string, unknown> = {
        submission_id: submissionId,
        outcome: 'correct',
        retry_allowed: false,
        score_awarded: pointsAwarded,
        score_total: completion ? completion.final_score : newTotalScore,
        question_state: 'correct',
        deadline_at: deadlineIso,
        server_time: nowTs.toISOString(),
        message: 'Correct!',
        status: completion ? 'completed' : 'active',
        ...(completion
          ? {
              session_id: completion.session_id,
              completed_at: completion.completed_at,
              final_score: completion.final_score,
              score_version: completion.score_version,
              outcomes: completion.outcomes
            }
          : {})
      };

      await insertSubmission(client, {
        submissionId,
        sessionQuestionId: targetQ.session_question_id,
        idempotencyKey: params.idempotencyKey,
        requestHash: params.requestHash,
        rawAnswer: params.rawAnswer,
        normalizedAnswer,
        outcome: 'correct',
        matchedMappingId: match.mapping_id,
        pointsAwarded,
        receivedAt: nowTs,
        responseSnapshot: correctResponse
      });

      return { statusCode: 200, body: correctResponse };
    },
    params.logger
  );
}

export async function advanceSession(params: {
  pool: Pool;
  logger: Logger;
  sessionId: string;
  playerId: string;
  expectedPosition: number | undefined;
  idempotencyKey: string;
  requestHash: string;
  idempotencyTtlHours: number;
}): Promise<{ statusCode: number; body: Record<string, unknown> }> {
  return withTransaction(
    params.pool,
    async (client) => {
      // 1. Atomic claim-first idempotency check
      const claim = await claimIdempotencyKey(client, {
        playerId: params.playerId,
        operation: 'session_advance',
        idempotencyKey: params.idempotencyKey,
        requestHash: params.requestHash,
        ttlHours: params.idempotencyTtlHours
      });

      if (claim.action === 'REPLAY') {
        return {
          statusCode: claim.response_status ?? 200,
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

      // 2. Deterministic lock order: game_sessions first, then session_questions ascending
      const session = await lockSessionForUpdate(client, params.sessionId);
      if (!session || session.player_id !== params.playerId) {
        throw new AppError({
          statusCode: 404,
          code: 'SESSION_NOT_FOUND',
          message: 'Session not found'
        });
      }

      const questions = await lockSessionQuestionsForUpdate(client, session.session_id);
      const nowTs = await sampleDbClockTimestamp(client);

      if (session.status === 'abandoned') {
        throw new AppError({
          statusCode: 409,
          code: 'SESSION_NOT_ACTIVE',
          message: 'Session has been abandoned'
        });
      }

      if (session.status === 'completed') {
        if (params.expectedPosition !== undefined && params.expectedPosition !== 7) {
          throw new AppError({
            statusCode: 409,
            code: 'POSITION_CONFLICT',
            message: 'Session is already completed past the expected position'
          });
        }
        throw new AppError({
          statusCode: 409,
          code: 'SESSION_NOT_ACTIVE',
          message: 'Session is already completed'
        });
      }

      const nonPending = questions.filter((q) => q.state !== 'pending');
      const activeQ = questions.find((q) => q.state === 'active');
      const currentQ = activeQ ?? nonPending[nonPending.length - 1];

      if (!currentQ) {
        throw new AppError({
          statusCode: 500,
          code: 'INTERNAL_ERROR',
          message: 'Session has no active or resolved questions'
        });
      }

      // 3. Validate expected_position if supplied
      if (params.expectedPosition !== undefined && currentQ.position !== params.expectedPosition) {
        throw new AppError({
          statusCode: 409,
          code: 'POSITION_CONFLICT',
          message: 'Session position does not match expected_position'
        });
      }

      // 4. Resolve expired active question, or reject if still active before deadline
      if (currentQ.state === 'active') {
        if (currentQ.deadline_at && nowTs.getTime() >= currentQ.deadline_at.getTime()) {
          await markQuestionTimedOut(client, {
            sessionQuestionId: currentQ.session_question_id,
            resolvedAt: nowTs
          });
          currentQ.state = 'timed_out';
          currentQ.resolved_at = nowTs;
          currentQ.score_awarded = 0;
        } else {
          throw new AppError({
            statusCode: 409,
            code: 'SESSION_NOT_READY',
            message: 'Current question is still active before its deadline'
          });
        }
      }

      // 5. If position 7 is terminal, automatically complete via shared helper
      if (currentQ.position === 7) {
        const completed = await completeSession(client, {
          session,
          questions,
          completedAt: nowTs
        });

        const completedBody: Record<string, unknown> = {
          session_id: completed.session_id,
          status: 'completed',
          position: 7,
          total_questions: 7,
          score: completed.final_score,
          server_time: nowTs.toISOString(),
          completed_at: completed.completed_at,
          final_score: completed.final_score,
          score_version: completed.score_version,
          outcomes: completed.outcomes
        };

        await completeIdempotencyKey(client, {
          recordId: claim.idempotency_record_id,
          responseStatus: 200,
          responseSnapshot: completedBody,
          resourceId: session.session_id
        });

        return { statusCode: 200, body: completedBody };
      }

      // 6. Activate next pending question with single-sampled clock_timestamp()
      const nextQ = questions.find((q) => q.position === currentQ.position + 1);
      if (!nextQ || nextQ.state !== 'pending') {
        throw new AppError({
          statusCode: 409,
          code: 'POSITION_CONFLICT',
          message: 'Next question is not in pending state'
        });
      }

      const activated = await activatePendingSessionQuestion(client, nextQ.session_question_id);

      const advanceBody: Record<string, unknown> = {
        session_id: session.session_id,
        status: 'active',
        position: nextQ.position,
        total_questions: 7,
        score: session.total_score,
        server_time: activated.started_at.toISOString(),
        current_question: {
          question_id: nextQ.question_id,
          revision: nextQ.question_revision,
          prompt: nextQ.prompt,
          category: nextQ.category,
          position: nextQ.position
        },
        deadline_at: activated.deadline_at.toISOString()
      };

      await completeIdempotencyKey(client, {
        recordId: claim.idempotency_record_id,
        responseStatus: 200,
        responseSnapshot: advanceBody,
        resourceId: session.session_id
      });

      return { statusCode: 200, body: advanceBody };
    },
    params.logger
  );
}
