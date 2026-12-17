import type { Pool, PoolClient } from 'pg';

export interface PlayerRow {
  player_id: string;
  created_at: Date;
  privacy_version: string;
}

export interface CredentialAuthRow {
  credential_id: string;
  player_id: string;
  credential_hash: string;
  credential_status: string;
  expires_at: Date | null;
  revoked_at: Date | null;
  is_expired: boolean;
  player_status: string;
}

export async function insertAnonymousPlayer(
  client: PoolClient,
  params: { playerId: string; privacyVersion: string }
): Promise<PlayerRow> {
  const result = await client.query<PlayerRow>(
    `INSERT INTO public.players (player_id, auth_user_id, status, privacy_version)
     VALUES ($1, NULL, 'active', $2)
     RETURNING player_id, created_at, privacy_version`,
    [params.playerId, params.privacyVersion]
  );

  const row = result.rows[0];
  if (!row) {
    throw new Error('Failed to insert anonymous player');
  }
  return row;
}

export async function insertPlayerCredential(
  client: PoolClient,
  params: { playerId: string; credentialHash: string }
): Promise<string> {
  const result = await client.query<{ credential_id: string }>(
    `INSERT INTO public.player_credentials (player_id, credential_hash, status)
     VALUES ($1, $2, 'active')
     RETURNING credential_id`,
    [params.playerId, params.credentialHash]
  );

  const row = result.rows[0];
  if (!row) {
    throw new Error('Failed to insert player credential');
  }
  return row.credential_id;
}

export async function findCredentialForAuth(
  pool: Pool,
  credentialHash: string
): Promise<CredentialAuthRow | null> {
  const result = await pool.query<CredentialAuthRow>(
    `SELECT
       pc.credential_id,
       pc.player_id,
       pc.credential_hash,
       pc.status AS credential_status,
       pc.expires_at,
       pc.revoked_at,
       (pc.expires_at IS NOT NULL AND pc.expires_at <= clock_timestamp()) AS is_expired,
       p.status AS player_status
     FROM public.player_credentials pc
     JOIN public.players p ON p.player_id = pc.player_id
     WHERE pc.credential_hash = $1`,
    [credentialHash]
  );

  return result.rows[0] ?? null;
}

export async function touchCredentialLastUsed(pool: Pool, credentialId: string): Promise<void> {
  await pool.query(
    `UPDATE public.player_credentials
     SET last_used_at = clock_timestamp()
     WHERE credential_id = $1
       AND (last_used_at IS NULL OR last_used_at < clock_timestamp() - interval '60 seconds')`,
    [credentialId]
  );
}
