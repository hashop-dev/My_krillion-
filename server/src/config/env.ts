import { z } from 'zod';

const DURATION_PATTERN = /^(\d+)\s*(ms|s|m|h|d)$/i;

const UNIT_MULTIPLIERS_MS: Record<string, number> = {
  ms: 1,
  s: 1000,
  m: 60 * 1000,
  h: 60 * 60 * 1000,
  d: 24 * 60 * 60 * 1000
};

/**
 * Parses a positive duration string (e.g. "24h", "30m", "5s", "500ms") into milliseconds.
 */
export function parseDurationToMs(raw: string): number {
  const match = DURATION_PATTERN.exec(raw.trim());
  if (!match) {
    throw new Error(`Invalid duration format "${raw}" (expected e.g. 24h, 30m, 5s, 500ms)`);
  }
  const amount = Number(match[1]);
  const unit = (match[2] ?? '').toLowerCase();
  const multiplier = UNIT_MULTIPLIERS_MS[unit];
  if (multiplier === undefined) {
    throw new Error(`Invalid duration unit "${unit}" in "${raw}"`);
  }
  const ms = amount * multiplier;
  if (!Number.isSafeInteger(ms) || ms <= 0) {
    throw new Error(`Duration "${raw}" must be a positive safe integer in milliseconds`);
  }
  return ms;
}

const envSchema = z.object({
  NODE_ENV: z.enum(['development', 'test', 'production']).default('development'),
  PORT: z.coerce.number().int().min(1).max(65535).default(3001),
  DATABASE_URL: z
    .string()
    .trim()
    .min(1, 'DATABASE_URL is required')
    .refine(
      (val) => val.startsWith('postgres://') || val.startsWith('postgresql://'),
      'DATABASE_URL must be a valid PostgreSQL connection URI'
    ),
  LOG_LEVEL: z
    .enum(['fatal', 'error', 'warn', 'info', 'debug', 'trace', 'silent'])
    .default('info'),
  DB_POOL_MAX: z.coerce.number().int().min(1).max(100).default(10),
  DB_IDLE_TIMEOUT_MS: z.coerce.number().int().min(100).default(30000),
  DB_CONNECTION_TIMEOUT_MS: z.coerce.number().int().min(100).default(5000),
  IDEMPOTENCY_TTL_HOURS: z.coerce.number().int().min(1).max(8760).default(24),
  SESSION_ABANDON_AFTER: z
    .string()
    .trim()
    .optional()
    .refine((val) => val === undefined || val === '' || DURATION_PATTERN.test(val), {
      message: 'SESSION_ABANDON_AFTER must be a duration such as 24h, 30m, 5s, or 500ms'
    }),
  SESSION_ABANDON_AFTER_HOURS: z.coerce.number().int().min(1).max(8760).optional(),
  TIMEOUT_SWEEPER_INTERVAL_MS: z.coerce.number().int().min(500).default(5000),
  ABANDONMENT_SWEEPER_INTERVAL_MS: z.coerce.number().int().min(1000).default(60000),
  IDEMPOTENCY_PRUNER_INTERVAL_MS: z.coerce.number().int().min(1000).optional(),
  IDEMPOTENCY_PRUNE_INTERVAL_MS: z.coerce.number().int().min(1000).optional(),
  TIMEOUT_SWEEPER_BATCH_SIZE: z.coerce.number().int().min(1).max(1000).default(100),
  ABANDONMENT_SWEEPER_BATCH_SIZE: z.coerce.number().int().min(1).max(1000).default(100),
  IDEMPOTENCY_PRUNER_BATCH_SIZE: z.coerce.number().int().min(1).max(5000).default(500),
  ANSWER_MAX_LENGTH: z.coerce.number().int().min(1).max(1000).default(200),
  CREDENTIAL_HMAC_PEPPER: z.string().trim().optional(),
  ANONYMOUS_PLAYER_RATE_LIMIT_WINDOW_MS: z.coerce.number().int().min(1000).default(60000),
  ANONYMOUS_PLAYER_RATE_LIMIT_MAX: z.coerce.number().int().min(1).max(10000).default(10)
}).superRefine((data, ctx) => {
  if (data.SESSION_ABANDON_AFTER && data.SESSION_ABANDON_AFTER.length > 0) {
    try {
      parseDurationToMs(data.SESSION_ABANDON_AFTER);
    } catch (err) {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        path: ['SESSION_ABANDON_AFTER'],
        message: (err as Error).message
      });
    }
  }

  const pepper = data.CREDENTIAL_HMAC_PEPPER ?? '';
  if (data.NODE_ENV !== 'test' && pepper.length === 0) {
    ctx.addIssue({
      code: z.ZodIssueCode.custom,
      path: ['CREDENTIAL_HMAC_PEPPER'],
      message: 'CREDENTIAL_HMAC_PEPPER is required outside test environment'
    });
    return;
  }
  if (pepper.length > 0 && pepper.length < 32) {
    ctx.addIssue({
      code: z.ZodIssueCode.custom,
      path: ['CREDENTIAL_HMAC_PEPPER'],
      message: 'CREDENTIAL_HMAC_PEPPER must be at least 32 characters for cryptographic entropy'
    });
  }
  if (pepper.startsWith('rk_anon_')) {
    ctx.addIssue({
      code: z.ZodIssueCode.custom,
      path: ['CREDENTIAL_HMAC_PEPPER'],
      message: 'CREDENTIAL_HMAC_PEPPER must not be an anonymous player credential'
    });
  }
}).transform((data) => {
  const sessionAbandonAfter =
    data.SESSION_ABANDON_AFTER && data.SESSION_ABANDON_AFTER.length > 0
      ? data.SESSION_ABANDON_AFTER
      : data.SESSION_ABANDON_AFTER_HOURS !== undefined
        ? `${data.SESSION_ABANDON_AFTER_HOURS}h`
        : '24h';

  const sessionAbandonAfterMs = parseDurationToMs(sessionAbandonAfter);
  const sessionAbandonAfterHours =
    data.SESSION_ABANDON_AFTER_HOURS ?? Math.max(1, Math.round(sessionAbandonAfterMs / (60 * 60 * 1000)));

  const prunerIntervalMs =
    data.IDEMPOTENCY_PRUNER_INTERVAL_MS ?? data.IDEMPOTENCY_PRUNE_INTERVAL_MS ?? 3600000;

  return {
    ...data,
    SESSION_ABANDON_AFTER: sessionAbandonAfter,
    SESSION_ABANDON_AFTER_MS: sessionAbandonAfterMs,
    SESSION_ABANDON_AFTER_HOURS: sessionAbandonAfterHours,
    IDEMPOTENCY_PRUNER_INTERVAL_MS: prunerIntervalMs,
    IDEMPOTENCY_PRUNE_INTERVAL_MS: prunerIntervalMs
  };
});

export type AppEnv = z.infer<typeof envSchema>;

/**
 * Parses and validates environment variables.
 * Never includes raw secret values in thrown validation errors.
 */
export function parseEnv(rawEnv: Record<string, string | undefined>): AppEnv {
  const result = envSchema.safeParse(rawEnv);
  if (!result.success) {
    const issueSummary = result.error.issues
      .map((issue) => `${issue.path.join('.') || 'env'}: ${issue.message}`)
      .join('; ');
    throw new Error(`Invalid environment configuration: ${issueSummary}`);
  }
  return result.data;
}
