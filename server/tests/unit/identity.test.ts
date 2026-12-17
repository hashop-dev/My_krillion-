import { describe, expect, it, vi } from 'vitest';
import type { Pool, PoolClient } from 'pg';
import {
  createAnonymousPlayer,
  generateAnonymousCredential,
  hashCredential,
  isValidAnonymousCredentialFormat,
  timingSafeEqualStrings
} from '../../src/services/identity.service.js';
import { extractBearerToken } from '../../src/middleware/auth.js';
import { createLogger } from '../../src/logging/logger.js';

const TEST_PEPPER = 'abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789';

describe('identity.service & auth helpers', () => {
  it('generates high-entropy 256-bit random credentials', () => {
    const c1 = generateAnonymousCredential();
    const c2 = generateAnonymousCredential();

    expect(c1).not.toBe(c2);
    expect(isValidAnonymousCredentialFormat(c1)).toBe(true);
    expect(isValidAnonymousCredentialFormat(c2)).toBe(true);
    expect(c1.startsWith('rk_anon_')).toBe(true);
  });

  it('hashes credentials deterministically with HMAC-SHA256 pepper', () => {
    const raw = generateAnonymousCredential();
    const h1 = hashCredential(raw, TEST_PEPPER);
    const h2 = hashCredential(raw, TEST_PEPPER);
    const hDiffPepper = hashCredential(raw, 'fedcba9876543210fedcba9876543210fedcba9876543210fedcba9876543210');

    expect(h1).toHaveLength(64);
    expect(h1).toBe(h2);
    expect(h1).not.toBe(hDiffPepper);
    expect(h1).not.toContain(raw);
    expect(() => hashCredential(raw, 'short')).toThrow(/CREDENTIAL_HMAC_PEPPER/);
  });

  it('performs timing-safe string comparison and bearer extraction', () => {
    expect(timingSafeEqualStrings('abcd', 'abcd')).toBe(true);
    expect(timingSafeEqualStrings('abcd', 'abce')).toBe(false);
    expect(timingSafeEqualStrings('abcd', 'abc')).toBe(false);

    expect(extractBearerToken('Bearer rk_anon_token')).toBe('rk_anon_token');
    expect(extractBearerToken('bearer rk_anon_token')).toBe('rk_anon_token');
    expect(extractBearerToken(undefined)).toBeNull();
    expect(extractBearerToken('Basic abc')).toBeNull();
    expect(extractBearerToken('Bearer')).toBeNull();
    expect(extractBearerToken('Bearer a b')).toBeNull();
  });

  it('rolls back player creation transaction on credential insert failure', async () => {
    const logger = createLogger({ NODE_ENV: 'test', LOG_LEVEL: 'silent' });
    const client = {
      query: vi.fn(async (sql: string) => {
        if (sql.includes('INSERT INTO public.players')) {
          return {
            rows: [
              {
                player_id: '11111111-1111-1111-1111-111111111111',
                created_at: new Date(),
                privacy_version: 'v1'
              }
            ]
          };
        }
        if (sql.includes('INSERT INTO public.player_credentials')) {
          throw new Error('simulated credential insert failure');
        }
        return { rows: [] };
      }),
      release: vi.fn()
    } as unknown as PoolClient;

    const pool = {
      connect: vi.fn(async () => client)
    } as unknown as Pool;

    await expect(
      createAnonymousPlayer({
        pool,
        logger,
        pepper: TEST_PEPPER,
        privacyVersion: 'v1'
      })
    ).rejects.toThrow('simulated credential insert failure');

    const queries = (client.query as ReturnType<typeof vi.fn>).mock.calls.map((c) => c[0]);
    expect(queries[0]).toBe('BEGIN');
    expect(queries[queries.length - 1]).toBe('ROLLBACK');
    expect(client.release).toHaveBeenCalledTimes(1);
  });
});
