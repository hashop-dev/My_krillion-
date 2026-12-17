import { Router } from 'express';
import type { Pool } from 'pg';
import type { Logger } from 'pino';
import { checkDatabaseHealth } from '../db/pool.js';

export function createHealthRouter(pool: Pool, logger: Logger): Router {
  const router = Router();

  router.get('/healthz', (_req, res) => {
    res.status(200).json({
      status: 'ok',
      timestamp: new Date().toISOString()
    });
  });

  router.get('/readyz', async (req, res) => {
    try {
      await checkDatabaseHealth(pool);
      res.status(200).json({
        status: 'ready',
        database: 'ok'
      });
    } catch (err) {
      const safeMessage = err instanceof Error ? err.message : 'Unknown database error';
      logger.warn({ request_id: req.requestId, reason: safeMessage }, 'Readiness check failed');
      res.status(503).json({
        code: 'SERVICE_UNAVAILABLE',
        message: 'Database is unavailable',
        request_id: req.requestId
      });
    }
  });

  return router;
}
