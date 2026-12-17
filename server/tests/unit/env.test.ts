import { describe, expect, it } from 'vitest';
import { parseEnv } from '../../src/config/env.js';

const TEST_PEPPER = '0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef';

describe('parseEnv', () => {
  it('parses valid environment with confirmed operational defaults', () => {
    const env = parseEnv({
      DATABASE_URL: 'postgresql://rocket_api:localdev@127.0.0.1:54322/postgres',
      CREDENTIAL_HMAC_PEPPER: TEST_PEPPER
    });

    expect(env.NODE_ENV).toBe('development');
    expect(env.PORT).toBe(3001);
    expect(env.LOG_LEVEL).toBe('info');
    expect(env.DB_POOL_MAX).toBe(10);
    expect(env.DB_IDLE_TIMEOUT_MS).toBe(30000);
    expect(env.DB_CONNECTION_TIMEOUT_MS).toBe(5000);
    expect(env.IDEMPOTENCY_TTL_HOURS).toBe(24);
    expect(env.SESSION_ABANDON_AFTER).toBe('24h');
    expect(env.SESSION_ABANDON_AFTER_MS).toBe(24 * 60 * 60 * 1000);
    expect(env.SESSION_ABANDON_AFTER_HOURS).toBe(24);
    expect(env.TIMEOUT_SWEEPER_INTERVAL_MS).toBe(5000);
    expect(env.ABANDONMENT_SWEEPER_INTERVAL_MS).toBe(60000);
    expect(env.IDEMPOTENCY_PRUNER_INTERVAL_MS).toBe(3600000);
    expect(env.IDEMPOTENCY_PRUNE_INTERVAL_MS).toBe(3600000);
    expect(env.ANSWER_MAX_LENGTH).toBe(200);
    expect(env.ANONYMOUS_PLAYER_RATE_LIMIT_WINDOW_MS).toBe(60000);
    expect(env.ANONYMOUS_PLAYER_RATE_LIMIT_MAX).toBe(10);
  });

  it('requires CREDENTIAL_HMAC_PEPPER outside test environment and enforces entropy', () => {
    expect(() =>
      parseEnv({
        NODE_ENV: 'production',
        DATABASE_URL: 'postgresql://rocket_api:localdev@127.0.0.1:54322/postgres'
      })
    ).toThrow(/CREDENTIAL_HMAC_PEPPER/);

    expect(() =>
      parseEnv({
        NODE_ENV: 'development',
        DATABASE_URL: 'postgresql://rocket_api:localdev@127.0.0.1:54322/postgres',
        CREDENTIAL_HMAC_PEPPER: 'too-short'
      })
    ).toThrow(/32 characters/);

    expect(() =>
      parseEnv({
        NODE_ENV: 'development',
        DATABASE_URL: 'postgresql://rocket_api:localdev@127.0.0.1:54322/postgres',
        CREDENTIAL_HMAC_PEPPER: 'rk_anon_0123456789abcdef0123456789abcdef0123456789'
      })
    ).toThrow(/must not be an anonymous player credential/);
  });

  it('rejects missing DATABASE_URL without leaking values', () => {
    expect(() => parseEnv({ NODE_ENV: 'production' })).toThrow(/Invalid environment configuration/);
  });

  it('rejects non-postgres DATABASE_URL without echoing the secret string', () => {
    const badUrl = 'mysql://secretuser:supersecretpass@host:3306/db';
    let caught: Error | undefined;
    try {
      parseEnv({ DATABASE_URL: badUrl, CREDENTIAL_HMAC_PEPPER: TEST_PEPPER });
    } catch (err) {
      caught = err as Error;
    }
    expect(caught).toBeInstanceOf(Error);
    expect(caught?.message).toContain('DATABASE_URL');
    expect(caught?.message).not.toContain('supersecretpass');
  });

  it('rejects invalid PORT and pool settings', () => {
    expect(() =>
      parseEnv({
        DATABASE_URL: 'postgresql://rocket_api:pass@127.0.0.1:54322/postgres',
        CREDENTIAL_HMAC_PEPPER: TEST_PEPPER,
        PORT: '99999'
      })
    ).toThrow(/PORT/);

    expect(() =>
      parseEnv({
        DATABASE_URL: 'postgresql://rocket_api:pass@127.0.0.1:54322/postgres',
        CREDENTIAL_HMAC_PEPPER: TEST_PEPPER,
        DB_POOL_MAX: '0'
      })
    ).toThrow(/DB_POOL_MAX/);
  });
});
