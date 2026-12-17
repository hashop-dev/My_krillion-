import type { Logger } from 'pino';
import type { Pool } from 'pg';
import type { AppEnv } from '../config/env.js';
import { runAbandonmentSweep } from './abandonmentSweeper.js';
import { runIdempotencyPrune } from './idempotencyPruner.js';
import { runTimeoutSweep } from './timeoutSweeper.js';

export interface WorkerDefinition {
  name: string;
  intervalMs: number;
  run: () => Promise<Record<string, number>>;
}

export interface WorkerManager {
  start(): void;
  stop(): Promise<void>;
  isRunning(): boolean;
  triggerOnce(name: string): Promise<void>;
}

/**
 * Creates a lifecycle manager for periodic background workers with:
 * - Duplicate-start prevention
 * - Non-overlapping execution per worker
 * - Independent error isolation
 * - Graceful shutdown awaiting in-flight runs
 */
export function createWorkerManager(params: {
  logger: Logger;
  workers: WorkerDefinition[];
}): WorkerManager {
  const { logger, workers } = params;

  let started = false;
  let stopping = false;
  const timers = new Map<string, NodeJS.Timeout>();
  const inFlight = new Map<string, Promise<void>>();

  const executeWorker = async (worker: WorkerDefinition): Promise<void> => {
    if (stopping || inFlight.has(worker.name)) {
      return;
    }

    const runPromise = (async () => {
      const startedAt = Date.now();
      try {
        const metrics = await worker.run();
        const durationMs = Date.now() - startedAt;
        logger.debug(
          { worker: worker.name, durationMs, ...metrics },
          'Background worker cycle completed'
        );
      } catch (err) {
        const durationMs = Date.now() - startedAt;
        logger.error(
          {
            worker: worker.name,
            durationMs,
            err: err instanceof Error ? err.message : 'Unknown worker error'
          },
          'Background worker cycle failed'
        );
      } finally {
        inFlight.delete(worker.name);
      }
    })();

    inFlight.set(worker.name, runPromise);
    await runPromise;
  };

  return {
    start(): void {
      if (started) {
        return;
      }
      started = true;
      stopping = false;

      for (const worker of workers) {
        const timer = setInterval(() => {
          void executeWorker(worker);
        }, worker.intervalMs);
        timer.unref();
        timers.set(worker.name, timer);
      }

      logger.info(
        {
          workers: workers.map((w) => ({ name: w.name, intervalMs: w.intervalMs }))
        },
        'Background workers started'
      );
    },

    async stop(): Promise<void> {
      if (!started && inFlight.size === 0) {
        return;
      }

      stopping = true;
      for (const timer of timers.values()) {
        clearInterval(timer);
      }
      timers.clear();

      if (inFlight.size > 0) {
        await Promise.allSettled(Array.from(inFlight.values()));
      }

      started = false;
      logger.info('Background workers stopped');
    },

    isRunning(): boolean {
      return started && !stopping;
    },

    async triggerOnce(name: string): Promise<void> {
      const worker = workers.find((w) => w.name === name);
      if (!worker) {
        throw new Error(`Unknown worker: ${name}`);
      }
      await executeWorker(worker);
    }
  };
}

export function createRocketWorkers(params: {
  pool: Pool;
  env: AppEnv;
  logger: Logger;
}): WorkerManager {
  const { pool, env, logger } = params;

  const workers: WorkerDefinition[] = [
    {
      name: 'timeout_sweeper',
      intervalMs: env.TIMEOUT_SWEEPER_INTERVAL_MS,
      run: async () => {
        const result = await runTimeoutSweep(pool, logger, env.TIMEOUT_SWEEPER_BATCH_SIZE);
        return { ...result };
      }
    },
    {
      name: 'abandonment_sweeper',
      intervalMs: env.ABANDONMENT_SWEEPER_INTERVAL_MS,
      run: async () => {
        const result = await runAbandonmentSweep(pool, logger, {
          abandonAfterMs: env.SESSION_ABANDON_AFTER_MS,
          batchSize: env.ABANDONMENT_SWEEPER_BATCH_SIZE
        });
        return { ...result };
      }
    },
    {
      name: 'idempotency_pruner',
      intervalMs: env.IDEMPOTENCY_PRUNER_INTERVAL_MS,
      run: async () => {
        const result = await runIdempotencyPrune(pool, env.IDEMPOTENCY_PRUNER_BATCH_SIZE);
        return { ...result };
      }
    }
  ];

  return createWorkerManager({ logger, workers });
}
