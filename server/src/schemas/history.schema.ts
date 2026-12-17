import { z } from 'zod';
import { AppError } from '../errors/appError.js';

export const historyModeSchema = z.enum(['unlimited', 'daily']);

export const historyLimitSchema = z.coerce.number().int().min(1).max(50).default(20);

const cursorPayloadSchema = z
  .object({
    started_at: z.string().datetime({ offset: true }),
    session_id: z.string().uuid()
  })
  .strict();

export interface HistoryCursor {
  started_at: string;
  session_id: string;
}

export function encodeHistoryCursor(cursor: HistoryCursor): string {
  return Buffer.from(JSON.stringify(cursor), 'utf8').toString('base64url');
}

export function decodeHistoryCursor(rawCursor: string): HistoryCursor {
  try {
    if (!/^[A-Za-z0-9_-]+$/.test(rawCursor)) {
      throw new Error('Invalid base64url characters');
    }
    const json = Buffer.from(rawCursor, 'base64url').toString('utf8');
    const parsed = cursorPayloadSchema.safeParse(JSON.parse(json));
    if (!parsed.success) {
      throw new Error('Invalid cursor structure');
    }
    return parsed.data;
  } catch {
    throw new AppError({
      statusCode: 400,
      code: 'INVALID_CURSOR',
      message: 'Invalid pagination cursor'
    });
  }
}
