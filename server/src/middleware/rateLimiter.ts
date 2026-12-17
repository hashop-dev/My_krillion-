import type { RequestHandler } from 'express';
import { rateLimit } from 'express-rate-limit';
import type { AppEnv } from '../config/env.js';

export function createAnonymousPlayerRateLimiter(
  env: Pick<AppEnv, 'ANONYMOUS_PLAYER_RATE_LIMIT_WINDOW_MS' | 'ANONYMOUS_PLAYER_RATE_LIMIT_MAX'>
): RequestHandler {
  return rateLimit({
    windowMs: env.ANONYMOUS_PLAYER_RATE_LIMIT_WINDOW_MS,
    limit: env.ANONYMOUS_PLAYER_RATE_LIMIT_MAX,
    standardHeaders: 'draft-7',
    legacyHeaders: false,
    handler: (req, res) => {
      res.status(429).json({
        code: 'RATE_LIMITED',
        message: 'Too many requests; please try again later',
        request_id: req.requestId
      });
    }
  });
}

export function createPublicDailyRateLimiter(): RequestHandler {
  return rateLimit({
    windowMs: 60_000,
    limit: 60,
    standardHeaders: 'draft-7',
    legacyHeaders: false,
    handler: (req, res) => {
      res.status(429).json({
        code: 'RATE_LIMITED',
        message: 'Too many requests; please try again later',
        request_id: req.requestId
      });
    }
  });
}

export function createHistoryRateLimiter(): RequestHandler {
  return rateLimit({
    windowMs: 60_000,
    limit: 60,
    standardHeaders: 'draft-7',
    legacyHeaders: false,
    handler: (req, res) => {
      res.status(429).json({
        code: 'RATE_LIMITED',
        message: 'Too many requests; please try again later',
        request_id: req.requestId
      });
    }
  });
}
