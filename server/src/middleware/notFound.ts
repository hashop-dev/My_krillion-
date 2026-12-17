import type { NextFunction, Request, Response } from 'express';
import { AppError } from '../errors/appError.js';

export function notFoundHandler(_req: Request, _res: Response, next: NextFunction): void {
  next(
    new AppError({
      statusCode: 404,
      code: 'NOT_FOUND',
      message: 'Resource not found'
    })
  );
}
