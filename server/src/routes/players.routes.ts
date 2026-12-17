import { Router, type RequestHandler } from 'express';
import type { Pool } from 'pg';
import type { Logger } from 'pino';
import { createPlayersController } from '../controllers/players.controller.js';

export function createPlayersRouter(deps: {
  pool: Pool;
  logger: Logger;
  pepper: string;
  anonymousRateLimiter: RequestHandler;
}): Router {
  const router = Router();
  const controller = createPlayersController({
    pool: deps.pool,
    logger: deps.logger,
    pepper: deps.pepper
  });

  router.post('/anonymous', deps.anonymousRateLimiter, controller.createAnonymous);

  return router;
}
