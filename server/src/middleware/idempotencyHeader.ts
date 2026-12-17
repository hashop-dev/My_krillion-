import { createHash } from 'node:crypto';
import type { NextFunction, Request, Response } from 'express';
import { z } from 'zod';
import { AppError } from '../errors/appError.js';

const uuidSchema = z.string().uuid();

export interface IdempotencyContext {
  key: string;
  requestHash: string;
}

declare global {
  namespace Express {
    interface Request {
      idempotency?: IdempotencyContext;
    }
  }
}

export function canonicalizeForHash(value: unknown): string {
  if (value === null || typeof value !== 'object') {
    return JSON.stringify(value);
  }
  if (Array.isArray(value)) {
    return `[${value.map((item) => canonicalizeForHash(item)).join(',')}]`;
  }
  const entries = Object.entries(value as Record<string, unknown>)
    .filter(([, v]) => v !== undefined)
    .sort(([a], [b]) => a.localeCompare(b));
  return `{${entries.map(([k, v]) => `${JSON.stringify(k)}:${canonicalizeForHash(v)}`).join(',')}}`;
}

export function computeRequestHash(params: {
  method: string;
  path: string;
  body: unknown;
}): string {
  const payload = `${params.method.toUpperCase()}:${params.path}:${canonicalizeForHash(params.body ?? {})}`;
  return createHash('sha256').update(payload, 'utf8').digest('hex');
}

export function requireIdempotencyKey(req: Request, _res: Response, next: NextFunction): void {
  const rawKey = req.header('idempotency-key');
  const parsed = uuidSchema.safeParse(rawKey?.trim());

  if (!parsed.success) {
    next(
      new AppError({
        statusCode: 400,
        code: 'INVALID_REQUEST',
        message: 'Valid Idempotency-Key UUID header is required'
      })
    );
    return;
  }

  const normalizedPath = `${req.baseUrl}${req.path}`.replace(/\/+$/, '') || '/';

  req.idempotency = {
    key: parsed.data,
    requestHash: computeRequestHash({
      method: req.method,
      path: normalizedPath,
      body: req.body ?? {}
    })
  };
  next();
}
