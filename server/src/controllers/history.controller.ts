import type { NextFunction, Request, Response } from 'express';
import type { Pool } from 'pg';
import { AppError } from '../errors/appError.js';
import {
  decodeHistoryCursor,
  historyLimitSchema,
  historyModeSchema,
  type HistoryCursor
} from '../schemas/history.schema.js';
import { getPlayerHistory } from '../services/history.service.js';

export function createHistoryController(deps: { pool: Pool }) {
  return {
    async list(req: Request, res: Response, next: NextFunction): Promise<void> {
      try {
        if (!req.playerId) {
          throw new AppError({
            statusCode: 500,
            code: 'INTERNAL_ERROR',
            message: 'Missing request authentication context'
          });
        }

        const rawMode = req.query.mode;
        let mode: 'unlimited' | 'daily' | null = null;
        if (rawMode !== undefined) {
          const parsedMode = historyModeSchema.safeParse(rawMode);
          if (!parsedMode.success) {
            throw new AppError({
              statusCode: 400,
              code: 'INVALID_MODE',
              message: 'Invalid mode query parameter; expected unlimited or daily'
            });
          }
          mode = parsedMode.data;
        }

        const rawLimit = req.query.limit;
        const parsedLimit = historyLimitSchema.safeParse(rawLimit);
        if (!parsedLimit.success) {
          throw new AppError({
            statusCode: 400,
            code: 'INVALID_REQUEST',
            message: 'Invalid limit query parameter; expected integer between 1 and 50'
          });
        }

        const rawCursor = req.query.cursor;
        let cursor: HistoryCursor | null = null;
        if (rawCursor !== undefined) {
          if (typeof rawCursor !== 'string' || rawCursor.length === 0) {
            throw new AppError({
              statusCode: 400,
              code: 'INVALID_CURSOR',
              message: 'Invalid pagination cursor'
            });
          }
          cursor = decodeHistoryCursor(rawCursor);
        }

        const result = await getPlayerHistory({
          pool: deps.pool,
          playerId: req.playerId,
          mode,
          cursor,
          limit: parsedLimit.data
        });

        res.status(200).json(result);
      } catch (err) {
        next(err);
      }
    }
  };
}
