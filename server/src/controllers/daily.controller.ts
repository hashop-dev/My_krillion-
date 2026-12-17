import type { NextFunction, Request, Response } from 'express';
import type { Pool } from 'pg';
import type { Logger } from 'pino';
import { AppError } from '../errors/appError.js';
import { createDailySessionBodySchema, getDailyQuerySchema } from '../schemas/daily.schema.js';
import { createDailySession, getPublishedDailyChallenge } from '../services/daily.service.js';

export function createDailyController(deps: {
  pool: Pool;
  logger: Logger;
  idempotencyTtlHours: number;
}) {
  return {
    async getDaily(req: Request, res: Response, next: NextFunction): Promise<void> {
      try {
        const parsed = getDailyQuerySchema.safeParse(req.query);
        if (!parsed.success) {
          const isDateError = parsed.error.issues.some((i) => i.path.includes('date'));
          throw new AppError({
            statusCode: 400,
            code: isDateError ? 'INVALID_DATE' : 'INVALID_REQUEST',
            message: isDateError
              ? 'Invalid date query parameter; expected YYYY-MM-DD'
              : 'Invalid query parameters'
          });
        }

        const result = await getPublishedDailyChallenge({
          pool: deps.pool,
          utcDate: parsed.data.date ?? null
        });

        res.status(200).json(result);
      } catch (err) {
        next(err);
      }
    },

    async createDailySession(req: Request, res: Response, next: NextFunction): Promise<void> {
      try {
        if (!req.playerId || !req.idempotency) {
          throw new AppError({
            statusCode: 500,
            code: 'INTERNAL_ERROR',
            message: 'Missing request authentication or idempotency context'
          });
        }

        const parsed = createDailySessionBodySchema.safeParse(req.body ?? {});
        if (!parsed.success) {
          const isDateError = parsed.error.issues.some((i) => i.path.includes('date'));
          throw new AppError({
            statusCode: 400,
            code: isDateError ? 'INVALID_DATE' : 'INVALID_REQUEST',
            message: isDateError
              ? 'Invalid date field; expected YYYY-MM-DD'
              : 'Invalid request body'
          });
        }

        const result = await createDailySession({
          pool: deps.pool,
          logger: deps.logger,
          playerId: req.playerId,
          idempotencyKey: req.idempotency.key,
          requestHash: req.idempotency.requestHash,
          idempotencyTtlHours: deps.idempotencyTtlHours,
          utcDate: parsed.data.date ?? null
        });

        res.status(result.statusCode).json(result.body);
      } catch (err) {
        next(err);
      }
    }
  };
}
