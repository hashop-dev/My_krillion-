import { z } from 'zod';

export const DEFAULT_LOCALE = 'en';
export const SUPPORTED_LOCALES = new Set<string>(['en']);

export const createUnlimitedSessionBodySchema = z
  .object({
    mode: z.literal('unlimited'),
    locale: z.string().trim().min(1).max(16).optional()
  })
  .strict();

export const advanceSessionBodySchema = z
  .object({
    expected_position: z.number().int().min(1).max(7).optional()
  })
  .strict();

export type CreateUnlimitedSessionInput = z.infer<typeof createUnlimitedSessionBodySchema>;
export type AdvanceSessionInput = z.infer<typeof advanceSessionBodySchema>;
