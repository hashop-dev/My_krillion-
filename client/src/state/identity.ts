import { rocketApi } from '../api/client';

const STORAGE_KEY = 'rocket_anonymous_identity_v1';

export interface StoredPlayerIdentity {
  player_id: string;
  player_credential: string;
  created_at: string;
}

export function loadStoredIdentity(): StoredPlayerIdentity | null {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<StoredPlayerIdentity>;
    if (
      typeof parsed.player_id === 'string' &&
      typeof parsed.player_credential === 'string' &&
      parsed.player_credential.length > 0
    ) {
      return {
        player_id: parsed.player_id,
        player_credential: parsed.player_credential,
        created_at: parsed.created_at ?? ''
      };
    }
    return null;
  } catch {
    return null;
  }
}

export function saveStoredIdentity(identity: StoredPlayerIdentity): void {
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(identity));
  } catch {
    // Ignore storage quota errors in restricted browsing modes
  }
}

export function clearStoredIdentity(): void {
  try {
    window.localStorage.removeItem(STORAGE_KEY);
  } catch {
    // Ignore
  }
}

/**
 * Ensures an anonymous player credential exists locally before starting any session.
 * Plaintext credentials are never logged.
 */
export async function ensurePlayerIdentity(): Promise<StoredPlayerIdentity> {
  const existing = loadStoredIdentity();
  if (existing) {
    return existing;
  }
  const created = await rocketApi.createAnonymousPlayer();
  const identity: StoredPlayerIdentity = {
    player_id: created.player_id,
    player_credential: created.player_credential,
    created_at: created.created_at
  };
  saveStoredIdentity(identity);
  return identity;
}
