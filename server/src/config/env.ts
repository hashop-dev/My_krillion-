import { z } from 'zod';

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
  SESSION_ABANDON_AFTER_HOURS: z.coerce.number().int().min(1).max(8760).default(24),
  TIMEOUT_SWEEPER_INTERVAL_MS: z.coerce.number().int().min(500).default(5000),
  ABANDONMENT_SWEEPER_INTERVAL_MS: z.coerce.number().int().min(1000).default(60000),
  IDEMPOTENCY_PRUNE_INTERVAL_MS: z.coerce.number().int().min(1000).default(3600000),
  ANSWER_MAX_LENGTH: z.coerce.number().int().min(1).max(1000).default(200),
  CREDENTIAL_HMAC_PEPPER: z.string().trim().optional(),
  ANONYMOUS_PLAYER_RATE_LIMIT_WINDOW_MS: z.coerce.number().int().min(1000).default(60000),
  ANONYMOUS_PLAYER_RATE_LIMIT_MAX: z.coerce.number().int().min(1).max(10000).default(10)
}).superRefine((data, ctx) => {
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
