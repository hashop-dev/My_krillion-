import { z } from 'zod';

export const sessionIdParamSchema = z
  .object({
    session_id: z.string().uuid()
  })
  .strict();

export const submissionParamsSchema = z
  .object({
    session_id: z.string().uuid(),
    position: z.coerce.number().int().min(1).max(7)
  })
  .strict();

export const submitAnswerBodySchema = z
  .object({
    answer: z.string(),
    client_metadata: z.record(z.unknown()).optional()
  })
  .strict();

export type SubmitAnswerBody = z.infer<typeof submitAnswerBodySchema>;
