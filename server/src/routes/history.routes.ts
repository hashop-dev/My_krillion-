import { Router, type RequestHandler } from 'express';
import type { Pool } from 'pg';
import { createHistoryController } from '../controllers/history.controller.js';

export function createHistoryRouter(deps: {
  pool: Pool;
  authenticatePlayer: RequestHandler;
  historyRateLimiter: RequestHandler;
}): Router {
  const router = Router();
  const controller = createHistoryController({ pool: deps.pool });

  router.get('/', deps.authenticatePlayer, deps.historyRateLimiter, controller.list);

  return router;
}
