import { Writable } from 'node:stream';
import pino from 'pino';
import { describe, expect, it } from 'vitest';
import { REDACT_PATHS } from '../../src/logging/logger.js';

describe('logger secret redaction', () => {
  it('redacts authorization headers, credentials, database URLs, and submitted answers', () => {
    const lines: string[] = [];
    const stream = new Writable({
      write(chunk, _encoding, callback) {
        lines.push(chunk.toString('utf8'));
        callback();
      }
    });

    const logger = pino(
      {
        level: 'info',
        redact: {
          paths: REDACT_PATHS,
          censor: '[REDACTED]'
        }
      },
      stream
    );

    logger.info(
      {
        req: {
          headers: {
            authorization: 'Bearer rk_anon_super_secret_token',
            cookie: 'session=abc123'
          },
          body: {
            answer: 'Mars'
          }
        },
        config: {
          DATABASE_URL: 'postgresql://rocket_api:secret@127.0.0.1:54322/postgres',
          password: 'secret-password'
        },
        player_credential: 'rk_anon_secret_2'
      },
      'test log'
    );

    const output = lines.join('');
    expect(output).not.toContain('rk_anon_super_secret_token');
    expect(output).not.toContain('session=abc123');
    expect(output).not.toContain('secret-password');
    expect(output).not.toContain('rk_anon_secret_2');
    expect(output).not.toContain('postgresql://rocket_api:secret');
    expect(output).not.toContain('"answer":"Mars"');
    expect(output).toContain('[REDACTED]');
  });
});
