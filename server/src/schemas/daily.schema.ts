import { z } from 'zod';

const DATE_RE = /^\d{4}-\d{2}-\d{2}$/;

export function isValidUtcCalendarDate(dateStr: string): boolean {
  if (!DATE_RE.test(dateStr)) {
    return false;
  }
  const [yStr, mStr, dStr] = dateStr.split('-');
  const year = Number(yStr);
  const month = Number(mStr);
  const day = Number(dStr);
  const dt = new Date(Date.UTC(year, month - 1, day));
  return (
    dt.getUTCFullYear() === year &&
    dt.getUTCMonth() === month - 1 &&
    dt.getUTCDate() === day
  );
}

export const utcDateStringSchema = z
  .string()
  .trim()
  .refine(isValidUtcCalendarDate, 'Invalid YYYY-MM-DD UTC date');

export const getDailyQuerySchema = z
  .object({
    date: utcDateStringSchema.optional()
  })
  .strict();

export const createDailySessionBodySchema = z
  .object({
    date: utcDateStringSchema.optional()
  })
  .strict();
