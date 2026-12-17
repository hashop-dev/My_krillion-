import type { NextFunction, Request, Response } from 'express';
import type { Pool } from 'pg';
import type { Logger } from 'pino';
import { AppError } from '../errors/appError.js';
import { createAnonymousPlayerSchema } from '../schemas/player.schema.js';
import { createAnonymousPlayer } from '../services/identity.service.js';

export function createPlayersController(deps: { pool: Pool; logger: Logger; pepper: string }) {
  return {
    async createAnonymous(req: Request, res: Response, next: NextFunction): Promise<void> {
      try {
        const parsed = createAnonymousPlayerSchema.safeParse(req.body ?? {});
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

        const result = await createAnonymousPlayer({
          pool: deps.pool,
          logger: deps.logger,
          pepper: deps.pepper,
          privacyVersion: parsed.data.privacy_version
        });

        res.status(201).json(result);
      } catch (err) {
        next(err);
      }
    }
  };
}
