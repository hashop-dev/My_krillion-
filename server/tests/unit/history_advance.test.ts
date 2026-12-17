import { describe, expect, it } from 'vitest';
import {
  decodeHistoryCursor,
  encodeHistoryCursor,
  historyLimitSchema,
  historyModeSchema
} from '../../src/schemas/history.schema.js';
import { advanceSessionBodySchema } from '../../src/schemas/session.schema.js';

describe('history.schema & advanceSessionBodySchema', () => {
  it('encodes and decodes valid history cursors', () => {
    const cursor = {
      started_at: '2026-12-17T10:00:00.000Z',
      session_id: '11111111-1111-1111-1111-111111111111'
    };
    const encoded = encodeHistoryCursor(cursor);
    expect(decodeHistoryCursor(encoded)).toEqual(cursor);
  });

  it('rejects malformed history cursors with 400 INVALID_CURSOR', () => {
    for (const bad of ['not!base64', 'e30', Buffer.from('{"a":1}').toString('base64url')]) {
      let caught: unknown;
      try {
        decodeHistoryCursor(bad);
      } catch (err) {
        caught = err;
      }
      expect(caught).toMatchObject({ statusCode: 400, code: 'INVALID_CURSOR' });
    }
  });

  it('validates history mode and limit defaults/bounds', () => {
    expect(historyModeSchema.safeParse('unlimited').success).toBe(true);
    expect(historyModeSchema.safeParse('daily').success).toBe(true);
    expect(historyModeSchema.safeParse('arcade').success).toBe(false);

    expect(historyLimitSchema.parse(undefined)).toBe(20);
    expect(historyLimitSchema.parse('50')).toBe(50);
    expect(historyLimitSchema.safeParse('0').success).toBe(false);
    expect(historyLimitSchema.safeParse('51').success).toBe(false);
  });

  it('validates advanceSessionBodySchema and rejects forged fields', () => {
    expect(advanceSessionBodySchema.safeParse({}).success).toBe(true);
    expect(advanceSessionBodySchema.safeParse({ expected_position: 3 }).success).toBe(true);
    expect(advanceSessionBodySchema.safeParse({ expected_position: 0 }).success).toBe(false);
    expect(advanceSessionBodySchema.safeParse({ expected_position: 8 }).success).toBe(false);
    expect(advanceSessionBodySchema.safeParse({ score: 100 }).success).toBe(false);
  });
});
