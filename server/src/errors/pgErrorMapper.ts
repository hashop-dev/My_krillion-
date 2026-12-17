import { AppError } from './appError.js';

interface PgErrorLike {
  code?: string;
  constraint?: string;
}

const UNIQUE_CONSTRAINT_MAP: Record<string, { statusCode: number; code: string; message: string }> = {
  submissions_one_correct_uidx: {
    statusCode: 409,
    code: 'QUESTION_ALREADY_RESOLVED',
    message: 'Question has already been resolved'
  },
  submissions_question_idempotency_key: {
    statusCode: 409,
    code: 'IDEMPOTENCY_KEY_REUSED',
    message: 'Idempotency key has already been used for this question'
  },
  idempotency_records_player_op_key_key: {
    statusCode: 409,
    code: 'IDEMPOTENCY_KEY_REUSED',
    message: 'Idempotency key conflict'
  },
  session_questions_one_active_uidx: {
    statusCode: 409,
    code: 'SESSION_STATE_CONFLICT',
    message: 'Session already has an active question'
  },
  question_reservations_pkey: {
    statusCode: 503,
    code: 'SERVICE_UNAVAILABLE',
    message: 'Temporary allocation conflict; please retry'
  }
};

function isPgErrorLike(err: unknown): err is PgErrorLike {
  return typeof err === 'object' && err !== null && 'code' in err && typeof (err as PgErrorLike).code === 'string';
}

/**
 * Translates PostgreSQL SQLSTATE codes and constraint violations into safe AppError instances.
 * Never leaks SQL text, constraint internals, or connection details.
 */
export function mapPgError(err: unknown): AppError | null {
  if (!isPgErrorLike(err) || !err.code) {
    return null;
  }

  const sqlState = err.code;

  if (sqlState === '23505') {
    const mapped = err.constraint ? UNIQUE_CONSTRAINT_MAP[err.constraint] : undefined;
    if (mapped) {
      return new AppError(mapped);
    }
    return new AppError({
      statusCode: 409,
      code: 'RESOURCE_CONFLICT',
      message: 'Request conflicts with existing state'
    });
  }

  if (sqlState === '23503' || sqlState === '23514' || sqlState === '23001') {
    return new AppError({
      statusCode: 409,
      code: 'STATE_INTEGRITY_CONFLICT',
      message: 'Operation violates current state constraints'
    });
  }

  // Serialization / deadlock / lock timeout / query cancel
  if (sqlState === '40001' || sqlState === '40P01' || sqlState === '55P03' || sqlState === '57014') {
    return new AppError({
      statusCode: 503,
      code: 'SERVICE_UNAVAILABLE',
      message: 'Database temporarily busy; please retry'
    });
  }

  // Connection exception class (08xxx) or insufficient_resources (53xxx) or admin shutdown (57P01)
  if (sqlState.startsWith('08') || sqlState.startsWith('53') || sqlState === '57P01' || sqlState === '57P02' || sqlState === '57P03') {
    return new AppError({
      statusCode: 503,
      code: 'SERVICE_UNAVAILABLE',
      message: 'Database service is temporarily unavailable'
    });
  }

  return null;
}
