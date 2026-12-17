import { describe, expect, it } from 'vitest';
import {
  findExactAnswerMatch,
  normalizeAnswerText,
  validateAndNormalizeAnswer
} from '../../src/services/validation.service.js';
import { submitAnswerBodySchema } from '../../src/schemas/submission.schema.js';

describe('validation.service & submission.schema', () => {
  it('applies NFKC, trims whitespace, collapses internal spaces, and lowercases', () => {
    expect(normalizeAnswerText('  \uFF2D\uFF41\uFF52\uFF53  ')).toBe('mars');
    expect(normalizeAnswerText('  Rose   \t\n  Quartz  ')).toBe('rose quartz');
    expect(normalizeAnswerText('pEnCiL')).toBe('pencil');
  });

  it('preserves accents and punctuation (no aggressive stripping)', () => {
    expect(normalizeAnswerText('Café')).toBe('café');
    expect(normalizeAnswerText('Café')).not.toBe('cafe');
    expect(normalizeAnswerText("O'Connor")).toBe("o'connor");
  });

  it('rejects empty/whitespace-only and invalid UTF-8 lone surrogates with 422 ANSWER_REQUIRED', () => {
    expect(() => validateAndNormalizeAnswer('', 200)).toThrow(/at least one non-whitespace/);
    expect(() => validateAndNormalizeAnswer('   \t\n  ', 200)).toThrow(
      /at least one non-whitespace/
    );
    expect(() => validateAndNormalizeAnswer('bad\uD800text', 200)).toThrow(/valid UTF-8/);
  });

  it('enforces 200 Unicode code point maximum (413 ANSWER_TOO_LONG)', () => {
    const ok200 = '🚀'.repeat(200);
    expect(validateAndNormalizeAnswer(ok200, 200)).toBe(ok200);

    const tooLong201 = '🚀'.repeat(201);
    let caught: unknown;
    try {
      validateAndNormalizeAnswer(tooLong201, 200);
    } catch (err) {
      caught = err;
    }
    expect(caught).toMatchObject({ statusCode: 413, code: 'ANSWER_TOO_LONG' });
  });

  it('matches only exact normalized canonical/alias forms (no fuzzy matching)', () => {
    const candidates = [
      { mapping_id: 'm1', points: 60, normalized_forms: ['rose quartz', 'pink quartz'] }
    ];
    expect(findExactAnswerMatch('rose quartz', candidates)).toEqual({
      mapping_id: 'm1',
      points: 60
    });
    expect(findExactAnswerMatch('pink quartz', candidates)).toEqual({
      mapping_id: 'm1',
      points: 60
    });
    expect(findExactAnswerMatch('rose qaurtz', candidates)).toBeNull();
  });

  it('rejects forged fields in submitAnswerBodySchema', () => {
    expect(submitAnswerBodySchema.safeParse({ answer: 'Mars' }).success).toBe(true);
    expect(
      submitAnswerBodySchema.safeParse({ answer: 'Mars', client_metadata: { source: 'web' } })
        .success
    ).toBe(true);
    expect(submitAnswerBodySchema.safeParse({ answer: 'Mars', score: 100 }).success).toBe(false);
    expect(
      submitAnswerBodySchema.safeParse({ answer: 'Mars', client_time: '2026-12-17T00:00:00Z' })
        .success
    ).toBe(false);
  });
});
