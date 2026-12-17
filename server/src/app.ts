import express, { type Express } from 'express';
import type { Pool } from 'pg';
import type { Logger } from 'pino';
import type { AppEnv } from './config/env.js';
import { createHttpLogger } from './logging/logger.js';
import { requestContext } from './middleware/requestContext.js';
import { createAnonymousPlayerRateLimiter } from './middleware/rateLimiter.js';
import { notFoundHandler } from './middleware/notFound.js';
import { createErrorHandler } from './middleware/errorHandler.js';
import { createHealthRouter } from './routes/health.routes.js';
import { createPlayersRouter } from './routes/players.routes.js';

export interface AppDependencies {
  env: Pick<
    AppEnv,
    | 'CREDENTIAL_HMAC_PEPPER'
    | 'ANONYMOUS_PLAYER_RATE_LIMIT_WINDOW_MS'
    | 'ANONYMOUS_PLAYER_RATE_LIMIT_MAX'
  >;
  logger: Logger;
  pool: Pool;
}

export function createApp({ env, logger, pool }: AppDependencies): Express {
  const app = express();

  app.disable('x-powered-by');
  app.use(requestContext);
  app.use(createHttpLogger(logger));
  app.use(express.json({ limit: '16kb' }));

  app.use(createHealthRouter(pool, logger));

  const pepper = env.CREDENTIAL_HMAC_PEPPER ?? '';
  const anonymousRateLimiter = createAnonymousPlayerRateLimiter(env);
  app.use('/api/v1/players', createPlayersRouter({ pool, logger, pepper, anonymousRateLimiter }));

  app.use(notFoundHandler);
  app.use(createErrorHandler(logger));

  return app;
}
