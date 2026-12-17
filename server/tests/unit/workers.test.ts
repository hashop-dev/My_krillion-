import { describe, expect, it, vi } from 'vitest';
import { parseDurationToMs, parseEnv } from '../../src/config/env.js';
import { createLogger } from '../../src/logging/logger.js';
import { createWorkerManager } from '../../src/workers/workerManager.js';

const TEST_PEPPER = '0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef';

describe('M3B-7 duration and env configuration', () => {
  it('parses valid duration strings to milliseconds', () => {
    expect(parseDurationToMs('500ms')).toBe(500);
    expect(parseDurationToMs('5s')).toBe(5000);
    expect(parseDurationToMs('30m')).toBe(1800000);
    expect(parseDurationToMs('24h')).toBe(86400000);
    expect(parseDurationToMs('1d')).toBe(86400000);
  });

  it('rejects invalid duration strings', () => {
    expect(() => parseDurationToMs('0h')).toThrow(/positive safe integer/);
    expect(() => parseDurationToMs('24')).toThrow(/Invalid duration format/);
    expect(() => parseDurationToMs('abc')).toThrow(/Invalid duration format/);
  });

  it('parses SESSION_ABANDON_AFTER and IDEMPOTENCY_PRUNER_INTERVAL_MS', () => {
    const env = parseEnv({
      DATABASE_URL: 'postgresql://rocket_api:localdev@127.0.0.1:54322/postgres',
      CREDENTIAL_HMAC_PEPPER: TEST_PEPPER,
      SESSION_ABANDON_AFTER: '48h',
      IDEMPOTENCY_PRUNER_INTERVAL_MS: '1800000',
      TIMEOUT_SWEEPER_BATCH_SIZE: '25',
      ABANDONMENT_SWEEPER_BATCH_SIZE: '50',
      IDEMPOTENCY_PRUNER_BATCH_SIZE: '250'
    });

    expect(env.SESSION_ABANDON_AFTER).toBe('48h');
    expect(env.SESSION_ABANDON_AFTER_MS).toBe(48 * 60 * 60 * 1000);
    expect(env.IDEMPOTENCY_PRUNER_INTERVAL_MS).toBe(1800000);
    expect(env.IDEMPOTENCY_PRUNE_INTERVAL_MS).toBe(1800000);
    expect(env.TIMEOUT_SWEEPER_BATCH_SIZE).toBe(25);
    expect(env.ABANDONMENT_SWEEPER_BATCH_SIZE).toBe(50);
    expect(env.IDEMPOTENCY_PRUNER_BATCH_SIZE).toBe(250);
  });
});

describe('createWorkerManager', () => {
  const silentLogger = createLogger({
    NODE_ENV: 'test',
    LOG_LEVEL: 'silent'
  } as Parameters<typeof createLogger>[0]);

  it('prevents duplicate start calls and stops cleanly', async () => {
    let runCount = 0;
    const manager = createWorkerManager({
      logger: silentLogger,
      workers: [
        {
          name: 'test_worker',
          intervalMs: 25,
          run: async () => {
            runCount += 1;
            return { ok: 1 };
          }
        }
      ]
    });

    expect(manager.isRunning()).toBe(false);
    manager.start();
    manager.start();
    expect(manager.isRunning()).toBe(true);

    await new Promise((resolve) => setTimeout(resolve, 65));
    await manager.stop();
    expect(manager.isRunning()).toBe(false);
    expect(runCount).toBeGreaterThanOrEqual(1);

    const countAtStop = runCount;
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(runCount).toBe(countAtStop);
  });

  it('skips overlapping ticks for the same worker and awaits in-flight run on stop', async () => {
    let activeCount = 0;
    let maxConcurrent = 0;
    let completed = 0;
    let releaseFirst!: () => void;
    const firstStarted = new Promise<void>((resolve) => {
      const gate = new Promise<void>((res) => {
        releaseFirst = res;
      });
      void gate;
      resolve();
    });
    void firstStarted;

    let gateResolve!: () => void;
    const gatePromise = new Promise<void>((res) => {
      gateResolve = res;
    });

    const manager = createWorkerManager({
      logger: silentLogger,
      workers: [
        {
          name: 'slow_worker',
          intervalMs: 10,
          run: async () => {
            activeCount += 1;
            maxConcurrent = Math.max(maxConcurrent, activeCount);
            if (completed === 0) {
              await gatePromise;
            }
            activeCount -= 1;
            completed += 1;
            return { completed };
          }
        }
      ]
    });

    manager.start();
    await new Promise((resolve) => setTimeout(resolve, 45));
    expect(maxConcurrent).toBe(1);

    const stopPromise = manager.stop();
    gateResolve();
    await stopPromise;
    expect(completed).toBe(1);
    expect(activeCount).toBe(0);
  });

  it('isolates errors so one failing worker does not affect others', async () => {
    const healthySpy = vi.fn(async () => ({ ok: 1 }));
    const manager = createWorkerManager({
      logger: silentLogger,
      workers: [
        {
          name: 'failing_worker',
          intervalMs: 15,
          run: async () => {
            throw new Error('simulated worker failure');
          }
        },
        {
          name: 'healthy_worker',
          intervalMs: 15,
          run: healthySpy
        }
      ]
    });

    await manager.triggerOnce('failing_worker');
    await manager.triggerOnce('healthy_worker');
    expect(healthySpy).toHaveBeenCalledTimes(1);

    manager.start();
    await new Promise((resolve) => setTimeout(resolve, 45));
    await manager.stop();
    expect(healthySpy.mock.calls.length).toBeGreaterThanOrEqual(2);
  });
});
