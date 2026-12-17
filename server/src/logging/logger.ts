import pino, { type Logger } from 'pino';
import { pinoHttp, type HttpLogger } from 'pino-http';
import type { IncomingMessage, ServerResponse } from 'node:http';
import type { AppEnv } from '../config/env.js';

export const REDACT_PATHS = [
  'req.headers.authorization',
  'req.headers.cookie',
  'req.headers["x-api-key"]',
  'res.headers["set-cookie"]',
  'req.body',
  'password',
  'secret',
  'token',
  'credential',
  'player_credential',
  'credential_hash',
  'databaseUrl',
  'DATABASE_URL',
  'raw_answer',
  'answer',
  '*.password',
  '*.secret',
  '*.token',
  '*.credential',
  '*.player_credential',
  '*.credential_hash',
  '*.databaseUrl',
  '*.DATABASE_URL',
  'CREDENTIAL_HMAC_PEPPER',
  '*.CREDENTIAL_HMAC_PEPPER',
  'pepper',
  '*.pepper',
  '*.raw_answer',
  '*.answer'
];

export function createLogger(env: Pick<AppEnv, 'NODE_ENV' | 'LOG_LEVEL'>): Logger {
  const isDev = env.NODE_ENV === 'development';

  return pino({
    level: env.NODE_ENV === 'test' && env.LOG_LEVEL === 'info' ? 'silent' : env.LOG_LEVEL,
    redact: {
      paths: REDACT_PATHS,
      censor: '[REDACTED]'
    },
    ...(isDev
      ? {
          transport: {
            target: 'pino-pretty',
            options: {
              colorize: true,
              translateTime: 'SYS:standard',
              ignore: 'pid,hostname'
            }
          }
        }
      : {})
  });
}

export function createHttpLogger(logger: Logger): HttpLogger<IncomingMessage, ServerResponse> {
  return pinoHttp({
    logger,
    genReqId: (req) => {
      const existing = (req as IncomingMessage & { requestId?: string }).requestId;
      return existing ?? 'unknown';
    },
    customProps: (req) => ({
      request_id: (req as IncomingMessage & { requestId?: string }).requestId
    }),
    serializers: {
      req(req) {
        return {
          method: req.method,
          url: req.url,
          remoteAddress: req.remoteAddress
        };
      },
      res(res) {
        return {
          statusCode: res.statusCode
        };
      }
    }
  });
}
