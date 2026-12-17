import { describe, expect, it } from 'vitest';
import {
  createDailySessionBodySchema,
  getDailyQuerySchema,
  isValidUtcCalendarDate
} from '../../src/schemas/daily.schema.js';
import { canonicalizeForHash, computeRequestHash } from '../../src/middleware/idempotencyHeader.js';

describe('daily.schema & idempotency hashing', () => {
  it('validates strict UTC YYYY-MM-DD calendar dates', () => {
    expect(isValidUtcCalendarDate('2026-12-17')).toBe(true);
    expect(isValidUtcCalendarDate('2024-02-29')).toBe(true); // leap year
    expect(isValidUtcCalendarDate('2026-02-29')).toBe(false); // non-leap year
    expect(isValidUtcCalendarDate('2026-02-30')).toBe(false);
    expect(isValidUtcCalendarDate('2026-13-01')).toBe(false);
    expect(isValidUtcCalendarDate('17-12-2026')).toBe(false);

    expect(getDailyQuerySchema.safeParse({ date: '2026-12-17' }).success).toBe(true);
    expect(getDailyQuerySchema.safeParse({ date: '2026-02-30' }).success).toBe(false);
  });

  it('rejects unknown/forged fields in createDailySessionBodySchema', () => {
    expect(createDailySessionBodySchema.safeParse({}).success).toBe(true);
    expect(createDailySessionBodySchema.safeParse({ date: '2026-12-17' }).success).toBe(true);
    expect(createDailySessionBodySchema.safeParse({ score: 100 }).success).toBe(false);
    expect(createDailySessionBodySchema.safeParse({ mode: 'unlimited' }).success).toBe(false);
  });

  it('computes deterministic request hashes independent of JSON key order', () => {
    const h1 = computeRequestHash({
      method: 'POST',
      path: '/api/v1/daily/sessions',
      body: { b: 2, a: 1 }
    });
    const h2 = computeRequestHash({
      method: 'POST',
      path: '/api/v1/daily/sessions',
      body: { a: 1, b: 2 }
    });
    const hDiff = computeRequestHash({
      method: 'POST',
      path: '/api/v1/daily/sessions',
      body: { date: '2026-12-17' }
    });

    expect(h1).toBe(h2);
    expect(h1).not.toBe(hDiff);
    expect(canonicalizeForHash({ b: 2, a: undefined })).toBe('{"b":2}');
  });
});
