import type { NextFunction, Request, Response } from 'express';
import type { Pool } from 'pg';
import type { Logger } from 'pino';
import { AppError } from '../errors/appError.js';
import {
  submissionParamsSchema,
  submitAnswerBodySchema
} from '../schemas/submission.schema.js';
import { submitAnswer } from '../services/session.service.js';

export function createSubmissionsController(deps: {
  pool: Pool;
  logger: Logger;
  maxAnswerCodePoints: number;
}) {
  return {
    async submit(req: Request, res: Response, next: NextFunction): Promise<void> {
      try {
        if (!req.playerId || !req.idempotency) {
          throw new AppError({
            statusCode: 500,
            code: 'INTERNAL_ERROR',
            message: 'Missing request authentication or idempotency context'
          });
        }

        const parsedParams = submissionParamsSchema.safeParse(req.params);
        if (!parsedParams.success) {
          throw new AppError({
            statusCode: 400,
            code: 'INVALID_REQUEST',
            message: 'Invalid session_id or question position'
          });
        }

        const parsedBody = submitAnswerBodySchema.safeParse(req.body ?? {});
        if (!parsedBody.success) {
          throw new AppError({
            statusCode: 400,
            code: 'INVALID_REQUEST',
            message: 'Invalid submission request body',
            details: {
              issues: parsedBody.error.issues.map((issue) => ({
                path: issue.path.join('.'),
                message: issue.message
              }))
            }
          });
        }

        const result = await submitAnswer({
          pool: deps.pool,
          logger: deps.logger,
          sessionId: parsedParams.data.session_id,
          playerId: req.playerId,
          position: parsedParams.data.position,
          idempotencyKey: req.idempotency.key,
          requestHash: req.idempotency.requestHash,
          rawAnswer: parsedBody.data.answer,
          maxAnswerCodePoints: deps.maxAnswerCodePoints
        });

        res.status(result.statusCode).json(result.body);
      } catch (err) {
        next(err);
      }
    }
  };
}
