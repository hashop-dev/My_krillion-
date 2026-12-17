import { Router, type RequestHandler } from 'express';
import type { Pool } from 'pg';
import type { Logger } from 'pino';
import { createDailyController } from '../controllers/daily.controller.js';
import { requireIdempotencyKey } from '../middleware/idempotencyHeader.js';

export function createDailyRouter(deps: {
  pool: Pool;
  logger: Logger;
  idempotencyTtlHours: number;
  authenticatePlayer: RequestHandler;
  publicDailyRateLimiter: RequestHandler;
}): Router {
  const router = Router();
  const controller = createDailyController({
    pool: deps.pool,
    logger: deps.logger,
    idempotencyTtlHours: deps.idempotencyTtlHours
  });

  router.get('/', deps.publicDailyRateLimiter, controller.getDaily);
  router.post(
    '/sessions',
    deps.authenticatePlayer,
    requireIdempotencyKey,
    controller.createDailySession
  );

  return router;
}
