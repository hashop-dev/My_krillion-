import { z } from 'zod';

export const createAnonymousPlayerSchema = z
  .object({
    privacy_version: z.string().trim().min(1).max(32).default('v1')
  })
  .strict();

export type CreateAnonymousPlayerInput = z.infer<typeof createAnonymousPlayerSchema>;
