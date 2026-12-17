import { AppError } from '../errors/appError.js';

export function isValidUtf8String(value: string): boolean {
  return Buffer.from(value, 'utf8').toString('utf8') === value;
}

/**
 * Approved Rocket normalization pipeline:
 * 1. Validate UTF-8
 * 2. Unicode NFKC normalization
 * 3. Trim leading and trailing whitespace
 * 4. Collapse repeated internal whitespace
 * 5. Case-insensitive normalization
 */
export function normalizeAnswerText(raw: string): string {
  return raw.normalize('NFKC').trim().replace(/\s+/g, ' ').toLowerCase();
}

/**
 * Validates raw answer encoding and trimmed Unicode code point bounds [1..maxCodePoints],
 * returning the normalized string for exact canonical/alias lookup.
 */
export function validateAndNormalizeAnswer(raw: string, maxCodePoints: number): string {
  if (!isValidUtf8String(raw)) {
    throw new AppError({
      statusCode: 422,
      code: 'ANSWER_REQUIRED',
      message: 'Answer must be valid UTF-8 text'
    });
  }

  const nfkcTrimmed = raw.normalize('NFKC').trim();
  const codePointCount = [...nfkcTrimmed].length;

  if (codePointCount < 1) {
    throw new AppError({
      statusCode: 422,
      code: 'ANSWER_REQUIRED',
      message: 'Answer must contain at least one non-whitespace character'
    });
  }

  if (codePointCount > maxCodePoints) {
    throw new AppError({
      statusCode: 413,
      code: 'ANSWER_TOO_LONG',
      message: `Answer exceeds maximum length of ${maxCodePoints} characters`
    });
  }

  return nfkcTrimmed.replace(/\s+/g, ' ').toLowerCase();
}

export interface AnswerCandidate {
  mapping_id: string;
  points: number;
  normalized_forms: string[];
}

/**
 * Matches a normalized player answer against approved canonical labels and aliases.
 * No fuzzy or semantic matching is performed.
 */
export function findExactAnswerMatch(
  normalizedAnswer: string,
  candidates: AnswerCandidate[]
): { mapping_id: string; points: number } | null {
  for (const candidate of candidates) {
    if (candidate.normalized_forms.includes(normalizedAnswer)) {
      return {
        mapping_id: candidate.mapping_id,
        points: candidate.points
      };
    }
  }
  return null;
}
