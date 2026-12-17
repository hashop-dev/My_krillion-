import { createHmac, randomBytes, randomUUID, timingSafeEqual } from 'node:crypto';
import type { Pool } from 'pg';
import type { Logger } from 'pino';
import { withTransaction } from '../db/transaction.js';
import { AppError } from '../errors/appError.js';
import {
  findCredentialForAuth,
  insertAnonymousPlayer,
  insertPlayerCredential,
  touchCredentialLastUsed
} from '../repositories/player.repo.js';

export const ANON_CREDENTIAL_PREFIX = 'rk_anon_';
const ANON_CREDENTIAL_RE = /^rk_anon_[A-Za-z0-9_-]{43}$/;

export function generateAnonymousCredential(): string {
  // 256 bits (32 bytes) CSPRNG encoded as 43-char base64url
  return `${ANON_CREDENTIAL_PREFIX}${randomBytes(32).toString('base64url')}`;
}

export function hashCredential(rawCredential: string, pepper: string): string {
  if (!pepper || pepper.length < 32) {
    throw new Error('CREDENTIAL_HMAC_PEPPER is missing or insufficient');
  }
  return createHmac('sha256', pepper).update(rawCredential, 'utf8').digest('hex');
}

export function timingSafeEqualStrings(a: string, b: string): boolean {
  const bufA = Buffer.from(a, 'utf8');
  const bufB = Buffer.from(b, 'utf8');
  if (bufA.length !== bufB.length) {
    return false;
  }
  return timingSafeEqual(bufA, bufB);
}

export function isValidAnonymousCredentialFormat(rawCredential: string): boolean {
  return ANON_CREDENTIAL_RE.test(rawCredential);
}

export interface CreatedAnonymousPlayer {
  player_id: string;
  player_credential: string;
  created_at: string;
  privacy_version: string;
}

export async function createAnonymousPlayer(params: {
  pool: Pool;
  logger: Logger;
  pepper: string;
  privacyVersion: string;
}): Promise<CreatedAnonymousPlayer> {
  const playerId = randomUUID();
  const rawCredential = generateAnonymousCredential();
  const credentialHash = hashCredential(rawCredential, params.pepper);

  const player = await withTransaction(
    params.pool,
    async (client) => {
      const inserted = await insertAnonymousPlayer(client, {
        playerId,
        privacyVersion: params.privacyVersion
      });
      await insertPlayerCredential(client, {
        playerId: inserted.player_id,
        credentialHash
      });
      return inserted;
    },
    params.logger
  );

  return {
    player_id: player.player_id,
    player_credential: rawCredential,
    created_at: player.created_at.toISOString(),
    privacy_version: player.privacy_version
  };
}

export interface AuthenticatedPlayer {
  playerId: string;
  credentialId: string;
}

export async function authenticateAnonymousCredential(params: {
  pool: Pool;
  logger: Logger;
  pepper: string;
  rawCredential: string;
}): Promise<AuthenticatedPlayer> {
  if (!isValidAnonymousCredentialFormat(params.rawCredential)) {
    throw new AppError({
      statusCode: 401,
      code: 'AUTH_REQUIRED',
      message: 'Missing or invalid player credential'
    });
  }

  const computedHash = hashCredential(params.rawCredential, params.pepper);
  const row = await findCredentialForAuth(params.pool, computedHash);

  if (
    !row ||
    !timingSafeEqualStrings(row.credential_hash, computedHash) ||
    row.credential_status !== 'active' ||
    row.revoked_at !== null ||
    row.is_expired ||
    row.player_status !== 'active'
  ) {
    throw new AppError({
      statusCode: 401,
      code: 'AUTH_REQUIRED',
      message: 'Missing or invalid player credential'
    });
  }

  // Best-effort throttled last_used_at update; never fails an otherwise valid auth
  try {
    await touchCredentialLastUsed(params.pool, row.credential_id);
  } catch (err) {
    params.logger.warn(
      { err: err instanceof Error ? err.message : String(err) },
      'Failed to update credential last_used_at'
    );
  }

  return {
    playerId: row.player_id,
    credentialId: row.credential_id
  };
}
