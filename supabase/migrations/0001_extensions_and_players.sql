-- Migration 0001: Extensions, players, and anonymous player credentials
-- Follows approved Milestone 1 specification in DATABASE_SCHEMA.md.

-- A. Required PostgreSQL extensions
CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- B. players table
CREATE TABLE public.players (
    player_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    auth_user_id uuid NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    status text NOT NULL DEFAULT 'active',
    privacy_version text NOT NULL,
    CONSTRAINT players_status_chk CHECK (status IN ('active', 'suspended', 'merged'))
);

CREATE UNIQUE INDEX players_auth_user_id_uidx
    ON public.players (auth_user_id)
    WHERE auth_user_id IS NOT NULL;

CREATE INDEX players_status_idx
    ON public.players (status);

-- C. player_credentials table
-- Stores only HMAC-SHA256 hashes of backend-generated high-entropy tokens; never plaintext.
CREATE TABLE public.player_credentials (
    credential_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    player_id uuid NOT NULL,
    credential_hash text NOT NULL,
    status text NOT NULL DEFAULT 'active',
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    last_used_at timestamptz NULL,
    expires_at timestamptz NULL,
    revoked_at timestamptz NULL,
    CONSTRAINT player_credentials_player_id_fkey
        FOREIGN KEY (player_id)
        REFERENCES public.players (player_id)
        ON DELETE RESTRICT,
    CONSTRAINT player_credentials_credential_hash_key
        UNIQUE (credential_hash),
    CONSTRAINT player_credentials_status_chk
        CHECK (status IN ('active', 'rotated', 'revoked')),
    CONSTRAINT player_credentials_expires_at_chk
        CHECK (expires_at IS NULL OR expires_at > created_at),
    CONSTRAINT player_credentials_revoked_at_chk
        CHECK (revoked_at IS NULL OR status IN ('rotated', 'revoked'))
);

CREATE INDEX player_credentials_player_id_status_idx
    ON public.player_credentials (player_id, status);

-- D. Baseline client-access protection (RLS + privilege revocation)
ALTER TABLE public.players ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.player_credentials ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON public.players FROM anon, authenticated;
REVOKE ALL ON public.player_credentials FROM anon, authenticated;
