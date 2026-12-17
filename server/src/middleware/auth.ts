import type { NextFunction, Request, Response } from 'express';
import type { Pool } from 'pg';
import type { Logger } from 'pino';
import { AppError } from '../errors/appError.js';
import { authenticateAnonymousCredential } from '../services/identity.service.js';

declare global {
  namespace Express {
    interface Request {
      playerId?: string;
      credentialId?: string;
    }
  }
}

export function extractBearerToken(authorizationHeader: string | undefined): string | null {
  if (!authorizationHeader) {
    return null;
  }
  const parts = authorizationHeader.trim().split(/\s+/);
  if (parts.length !== 2) {
    return null;
  }
  const [scheme, token] = parts;
  if (!scheme || !token || scheme.toLowerCase() !== 'bearer') {
    return null;
  }
  return token;
}

export function createAuthMiddleware(deps: { pool: Pool; logger: Logger; pepper: string }) {
  return async function authenticatePlayer(
    req: Request,
    _res: Response,
    next: NextFunction
  ): Promise<void> {
    try {
      const token = extractBearerToken(req.header('authorization'));
      if (!token) {
        throw new AppError({
          statusCode: 401,
          code: 'AUTH_REQUIRED',
          message: 'Missing or invalid player credential'
        });
      }

      const identity = await authenticateAnonymousCredential({
        pool: deps.pool,
        logger: deps.logger,
        pepper: deps.pepper,
        rawCredential: token
      });

      req.playerId = identity.playerId;
      req.credentialId = identity.credentialId;
      next();
    } catch (err) {
      next(err);
    }
  };
}
