import 'dotenv/config';
import type { Server } from 'node:http';
import { parseEnv } from './config/env.js';
import { createLogger } from './logging/logger.js';
import { checkDatabaseHealth, closeDbPool, createDbPool } from './db/pool.js';
import { createApp } from './app.js';
import { createRocketWorkers } from './workers/workerManager.js';

const SHUTDOWN_TIMEOUT_MS = 10_000;

async function main(): Promise<void> {
  const env = parseEnv(process.env);
  const logger = createLogger(env);
  const pool = createDbPool(env, logger);

  try {
    await checkDatabaseHealth(pool);
    logger.info('PostgreSQL connection verified');
  } catch (err) {
    logger.fatal(
      { reason: err instanceof Error ? err.message : 'Database connection failed' },
      'Startup aborted: PostgreSQL is unreachable'
    );
    await closeDbPool(pool);
    process.exit(1);
  }

  const app = createApp({ env, logger, pool });
  const workers = createRocketWorkers({ pool, env, logger });

  const server: Server = app.listen(env.PORT, () => {
    logger.info({ port: env.PORT, env: env.NODE_ENV }, 'Rocket server listening');
    workers.start();
  });

  let shuttingDown = false;

  const shutdown = (signal: NodeJS.Signals): void => {
    if (shuttingDown) {
      return;
    }
    shuttingDown = true;
    logger.info({ signal }, 'Graceful shutdown initiated');

    const forceTimer = setTimeout(() => {
      logger.error('Shutdown timed out; forcing process exit');
      process.exit(1);
    }, SHUTDOWN_TIMEOUT_MS);
    forceTimer.unref();

    server.close(async (closeErr) => {
      if (closeErr) {
        logger.error({ err: closeErr.message }, 'HTTP server close error');
      }
      try {
        await workers.stop();
        await closeDbPool(pool);
        logger.info('PostgreSQL pool closed');
        clearTimeout(forceTimer);
        process.exit(closeErr ? 1 : 0);
      } catch (poolErr) {
        logger.error(
          { err: poolErr instanceof Error ? poolErr.message : String(poolErr) },
          'PostgreSQL pool close failed'
        );
        clearTimeout(forceTimer);
        process.exit(1);
      }
    });
  };

  process.on('SIGINT', () => shutdown('SIGINT'));
  process.on('SIGTERM', () => shutdown('SIGTERM'));
}

main().catch((err) => {
  console.error(err instanceof Error ? err.message : 'Fatal startup error');
  process.exit(1);
});
