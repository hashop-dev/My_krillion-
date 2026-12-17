import { Router, type RequestHandler } from 'express';
import type { Pool } from 'pg';
import type { Logger } from 'pino';
import { createSessionsController } from '../controllers/sessions.controller.js';
import { createSubmissionsController } from '../controllers/submissions.controller.js';
import { requireIdempotencyKey } from '../middleware/idempotencyHeader.js';

export function createSessionsRouter(deps: {
  pool: Pool;
  logger: Logger;
  idempotencyTtlHours: number;
  maxAnswerCodePoints: number;
  authenticatePlayer: RequestHandler;
}): Router {
  const router = Router();
  const sessionsController = createSessionsController({
    pool: deps.pool,
    logger: deps.logger,
    idempotencyTtlHours: deps.idempotencyTtlHours
  });
  const submissionsController = createSubmissionsController({
    pool: deps.pool,
    logger: deps.logger,
    maxAnswerCodePoints: deps.maxAnswerCodePoints
  });

  router.post(
    '/',
    deps.authenticatePlayer,
    requireIdempotencyKey,
    sessionsController.createSession
  );
  router.get(
    '/:session_id/current',
    deps.authenticatePlayer,
    sessionsController.getCurrent
  );
  router.post(
    '/:session_id/questions/:position/submissions',
    deps.authenticatePlayer,
    requireIdempotencyKey,
    submissionsController.submit
  );
  router.post(
    '/:session_id/advance',
    deps.authenticatePlayer,
    requireIdempotencyKey,
    sessionsController.advance
  );

  return router;
}
