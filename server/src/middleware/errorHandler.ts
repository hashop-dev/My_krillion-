import type { NextFunction, Request, Response } from 'express';
import type { Logger } from 'pino';
import { AppError } from '../errors/appError.js';
import { mapPgError } from '../errors/pgErrorMapper.js';

function isJsonSyntaxError(err: unknown): err is SyntaxError & { status?: number; type?: string } {
  return (
    err instanceof SyntaxError &&
    typeof err === 'object' &&
    err !== null &&
    'status' in err &&
    (err as { status?: number }).status === 400
  );
}

export function createErrorHandler(logger: Logger) {
  return function errorHandler(err: unknown, req: Request, res: Response, _next: NextFunction): void {
    const requestId = req.requestId || 'unknown';

    if (err instanceof AppError) {
      if (err.statusCode >= 500) {
        logger.error({ request_id: requestId, code: err.code }, err.message);
      } else {
        logger.warn({ request_id: requestId, code: err.code }, err.message);
      }

      res.status(err.statusCode).json({
        code: err.code,
        message: err.message,
        request_id: requestId,
        ...(err.details ? { details: err.details } : {})
      });
      return;
    }

    if (isJsonSyntaxError(err)) {
      res.status(400).json({
        code: 'INVALID_REQUEST',
        message: 'Malformed JSON request body',
        request_id: requestId
      });
      return;
    }

    const mappedPg = mapPgError(err);
    if (mappedPg) {
      if (mappedPg.statusCode >= 500) {
        logger.error({ request_id: requestId, code: mappedPg.code }, mappedPg.message);
      } else {
        logger.warn({ request_id: requestId, code: mappedPg.code }, mappedPg.message);
      }

      res.status(mappedPg.statusCode).json({
        code: mappedPg.code,
        message: mappedPg.message,
        request_id: requestId
      });
      return;
    }

    const safeErrInfo =
      err instanceof Error ? { name: err.name, message: err.message } : { type: typeof err };
    logger.error({ request_id: requestId, err: safeErrInfo }, 'Unhandled server error');

    res.status(500).json({
      code: 'INTERNAL_ERROR',
      message: 'An unexpected internal error occurred',
      request_id: requestId
    });
  };
}
