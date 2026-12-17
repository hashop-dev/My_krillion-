import { describe, expect, it } from 'vitest';
import { AppError } from '../../src/errors/appError.js';
import { mapPgError } from '../../src/errors/pgErrorMapper.js';

describe('AppError', () => {
  it('sets statusCode, code, message, and operational defaults', () => {
    const err = new AppError({
      statusCode: 409,
      code: 'QUESTION_POOL_EXHAUSTED',
      message: 'Not enough questions',
      details: { required_count: 7, available_count: 3 }
    });

    expect(err).toBeInstanceOf(Error);
    expect(err.statusCode).toBe(409);
    expect(err.code).toBe('QUESTION_POOL_EXHAUSTED');
    expect(err.details).toEqual({ required_count: 7, available_count: 3 });
    expect(err.isOperational).toBe(true);
  });
});

describe('mapPgError', () => {
  it('maps known unique constraint violations', () => {
    expect(mapPgError({ code: '23505', constraint: 'submissions_one_correct_uidx' })).toMatchObject({
      statusCode: 409,
      code: 'QUESTION_ALREADY_RESOLVED'
    });

    expect(mapPgError({ code: '23505', constraint: 'idempotency_records_player_op_key_key' })).toMatchObject({
      statusCode: 409,
      code: 'IDEMPOTENCY_KEY_REUSED'
    });

    expect(mapPgError({ code: '23505', constraint: 'question_reservations_pkey' })).toMatchObject({
      statusCode: 503,
      code: 'SERVICE_UNAVAILABLE'
    });
  });

  it('maps FK, check, and restrict violations to 409 STATE_INTEGRITY_CONFLICT', () => {
    for (const code of ['23503', '23514', '23001']) {
      expect(mapPgError({ code })).toMatchObject({
        statusCode: 409,
        code: 'STATE_INTEGRITY_CONFLICT'
      });
    }
  });

  it('maps deadlocks and connection errors to 503 SERVICE_UNAVAILABLE', () => {
    for (const code of ['40P01', '55P03', '08006', '57P01']) {
      expect(mapPgError({ code })).toMatchObject({
        statusCode: 503,
        code: 'SERVICE_UNAVAILABLE'
      });
    }
  });

  it('returns null for non-PostgreSQL errors', () => {
    expect(mapPgError(new Error('boom'))).toBeNull();
    expect(mapPgError(null)).toBeNull();
  });
});
