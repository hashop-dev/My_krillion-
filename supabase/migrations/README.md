# Database Migrations

This directory holds PostgreSQL schema migrations for Rocket, managed following Supabase conventions.

## Rules

- **Sequential numbering:** All SQL migration files must be sequentially numbered (e.g., `0001_initial_schema.sql`, or timestamped `YYYYMMDDHHMMSS_description.sql` in strict chronological order).
- **Version control:** Every migration must be committed to version control.
- **Immutability of applied migrations:** Existing migrations must never be silently rewritten or edited after they are committed/applied. Schema changes must be made by adding a new forward migration.
- **Schema alignment:** All database changes must follow the approved [DATABASE_SCHEMA.md](../../DATABASE_SCHEMA.md).
