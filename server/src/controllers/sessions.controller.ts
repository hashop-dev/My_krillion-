import type { NextFunction, Request, Response } from 'express';
import type { Pool } from 'pg';
import type { Logger } from 'pino';
import { AppError } from '../errors/appError.js';
import {
  advanceSessionBodySchema,
  createUnlimitedSessionBodySchema,
  DEFAULT_LOCALE,
  SUPPORTED_LOCALES
} from '../schemas/session.schema.js';
import { sessionIdParamSchema } from '../schemas/submission.schema.js';
import { createUnlimitedSession } from '../services/allocation.service.js';
import { advanceSession, getCurrentSession } from '../services/session.service.js';

export function createSessionsController(deps: {
  pool: Pool;
  logger: Logger;
  idempotencyTtlHours: number;
}) {
  return {
    async createSession(req: Request, res: Response, next: NextFunction): Promise<void> {
      try {
        if (!req.playerId || !req.idempotency) {
          throw new AppError({
            statusCode: 500,
            code: 'INTERNAL_ERROR',
            message: 'Missing request authentication or idempotency context'
          });
        }

        const parsed = createUnlimitedSessionBodySchema.safeParse(req.body ?? {});
        if (!parsed.success) {
          throw new AppError({
            statusCode: 400,
            code: 'INVALID_REQUEST',
            message: 'Invalid request body',
            details: {
              issues: parsed.error.issues.map((issue) => ({
                path: issue.path.join('.'),
                message: issue.message
              }))
            }
          });
        }

        const locale = parsed.data.locale ?? DEFAULT_LOCALE;
        if (!SUPPORTED_LOCALES.has(locale)) {
          throw new AppError({
            statusCode: 422,
            code: 'UNSUPPORTED_LOCALE',
            message: 'Requested locale is not supported'
          });
        }

        const result = await createUnlimitedSession({
          pool: deps.pool,
          logger: deps.logger,
          playerId: req.playerId,
          locale,
          idempotencyKey: req.idempotency.key,
          requestHash: req.idempotency.requestHash,
          idempotencyTtlHours: deps.idempotencyTtlHours
        });

        res.status(result.statusCode).json(result.body);
      } catch (err) {
        next(err);
      }
    },

    async getCurrent(req: Request, res: Response, next: NextFunction): Promise<void> {
      try {
        if (!req.playerId) {
          throw new AppError({
            statusCode: 500,
            code: 'INTERNAL_ERROR',
            message: 'Missing request authentication context'
          });
        }

        const parsedParams = sessionIdParamSchema.safeParse(req.params);
        if (!parsedParams.success) {
          throw new AppError({
            statusCode: 400,
            code: 'INVALID_REQUEST',
            message: 'Invalid session_id parameter'
          });
        }

        const result = await getCurrentSession({
          pool: deps.pool,
          logger: deps.logger,
          sessionId: parsedParams.data.session_id,
          playerId: req.playerId
        });

        res.status(200).json(result);
      } catch (err) {
        next(err);
      }
    },

    async advance(req: Request, res: Response, next: NextFunction): Promise<void> {
      try {
        if (!req.playerId || !req.idempotency) {
          throw new AppError({
            statusCode: 500,
            code: 'INTERNAL_ERROR',
            message: 'Missing request authentication or idempotency context'
          });
        }

        const parsedParams = sessionIdParamSchema.safeParse(req.params);
        if (!parsedParams.success) {
          throw new AppError({
            statusCode: 400,
            code: 'INVALID_REQUEST',
            message: 'Invalid session_id parameter'
          });
        }

        const parsedBody = advanceSessionBodySchema.safeParse(req.body ?? {});
        if (!parsedBody.success) {
          throw new AppError({
            statusCode: 400,
            code: 'INVALID_REQUEST',
            message: 'Invalid advance request body',
            details: {
              issues: parsedBody.error.issues.map((issue) => ({
                path: issue.path.join('.'),
                message: issue.message
              }))
            }
          });
        }

        const result = await advanceSession({
          pool: deps.pool,
          logger: deps.logger,
          sessionId: parsedParams.data.session_id,
          playerId: req.playerId,
          expectedPosition: parsedBody.data.expected_position,
          idempotencyKey: req.idempotency.key,
          requestHash: req.idempotency.requestHash,
          idempotencyTtlHours: deps.idempotencyTtlHours
        });

        res.status(result.statusCode).json(result.body);
      } catch (err) {
        next(err);
      }
    }
  };
}
