import { describe, expect, it } from 'vitest';
import {
  createUnlimitedSessionBodySchema,
  DEFAULT_LOCALE,
  SUPPORTED_LOCALES
} from '../../src/schemas/session.schema.js';
import { computeRequestHash } from '../../src/middleware/idempotencyHeader.js';
import { mapPgError } from '../../src/errors/pgErrorMapper.js';

describe('session.schema, locale, hashing & allocation error mapping', () => {
  it('validates unlimited session request body and defaults locale to en', () => {
    const parsed = createUnlimitedSessionBodySchema.safeParse({ mode: 'unlimited' });
    expect(parsed.success).toBe(true);
    if (parsed.success) {
      expect(parsed.data.locale ?? DEFAULT_LOCALE).toBe('en');
    }

    expect(createUnlimitedSessionBodySchema.safeParse({ mode: 'daily' }).success).toBe(false);
    expect(
      createUnlimitedSessionBodySchema.safeParse({ mode: 'unlimited', score: 100 }).success
    ).toBe(false);
  });

  it('recognizes supported vs unsupported locales', () => {
    expect(SUPPORTED_LOCALES.has('en')).toBe(true);
    expect(SUPPORTED_LOCALES.has('fr')).toBe(false);
  });

  it('produces distinct request hashes for different locales', () => {
    const hDefault = computeRequestHash({
      method: 'POST',
      path: '/api/v1/sessions',
      body: { mode: 'unlimited' }
    });
    const hEn = computeRequestHash({
      method: 'POST',
      path: '/api/v1/sessions',
      body: { mode: 'unlimited', locale: 'en' }
    });
    const hFr = computeRequestHash({
      method: 'POST',
      path: '/api/v1/sessions',
      body: { mode: 'unlimited', locale: 'fr' }
    });

    expect(hDefault).not.toBe(hFr);
    expect(hEn).not.toBe(hFr);
  });

  it('maps question_reservations_pkey unique violation to 503 SERVICE_UNAVAILABLE', () => {
    expect(mapPgError({ code: '23505', constraint: 'question_reservations_pkey' })).toMatchObject({
      statusCode: 503,
      code: 'SERVICE_UNAVAILABLE'
    });
  });
});
