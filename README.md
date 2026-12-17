# Rocket

Rocket is an original seven-question open-answer trivia game built on a React/Vite frontend, a Node.js/Express API, and Supabase PostgreSQL.

## Database (Supabase PostgreSQL)

PostgreSQL is the authoritative store for immutable question revisions, approved entity/alias mappings, versioned rarity scores, published UTC daily puzzles, permanent unlimited question reservations, sessions, submissions, and idempotency tombstones. See [DATABASE_SCHEMA.md](DATABASE_SCHEMA.md) for the approved schema design.

### Migrations (`supabase/migrations/`)

- Schema changes live in `supabase/migrations/` as sequentially numbered, version-controlled SQL files.
- Applied or committed migrations must never be silently rewritten; all changes require a new forward migration matching [DATABASE_SCHEMA.md](DATABASE_SCHEMA.md).
- See [supabase/migrations/README.md](supabase/migrations/README.md) for migration rules.

### Seed Data (`supabase/seed.sql`)

- `supabase/seed.sql` is reserved for non-sensitive local development and test fixtures (added after schema migrations are in place).

## Environment Configuration (`server/.env.example`)

- Backend environment placeholders are defined in [server/.env.example](server/.env.example):
  - `DATABASE_URL` (required, server-side only)
  - `SUPABASE_URL` (required)
  - `SUPABASE_PUBLISHABLE_KEY` (public-safe key when used)
  - `SUPABASE_SECRET_KEY` (required, strictly server-side only)
- Copy `server/.env.example` to `server/.env` locally. `.env` and `.env.*` files are excluded by [.gitignore](.gitignore).

## Specifications and Research

- **Milestone 1 Specifications:** [GAME_RULES.md](GAME_RULES.md), [DATABASE_SCHEMA.md](DATABASE_SCHEMA.md), [API_CONTRACT.md](API_CONTRACT.md), [SYSTEM_ARCHITECTURE.md](SYSTEM_ARCHITECTURE.md)
- **Phase 0 Research:** [ROCKET_TECHNICAL_SPECIFICATION.md](ROCKET_TECHNICAL_SPECIFICATION.md), [ANSWER_VALIDATION.md](ANSWER_VALIDATION.md), [RARITY_ENGINE.md](RARITY_ENGINE.md), [FRONTEND_ARCHITECTURE.md](FRONTEND_ARCHITECTURE.md), [NETWORK_BEHAVIOUR.md](NETWORK_BEHAVIOUR.md), [ENVIRONMENT_REPORT.md](ENVIRONMENT_REPORT.md), [REVERSE_ENGINEERING_REPORT.md](REVERSE_ENGINEERING_REPORT.md)
