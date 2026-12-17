-- Migration 0006: Dedicated rocket_importer role, least-privilege content/scoring grants,
-- scoped RLS policies, and trigger security adjustment for editorial promotion.
-- Preserves all existing rocket_api restrictions and all Migration 0005 immutability guards.

-- ============================================================================
-- 1. Dedicated rocket_importer Role (NOLOGIN, NOBYPASSRLS, No Hardcoded Password)
-- ============================================================================
-- Out-of-band credential provisioning (never store passwords in migrations):
--   ALTER ROLE rocket_importer WITH LOGIN PASSWORD '<environment_secret>';
-- Never expose rocket_importer credentials to the frontend or runtime API.

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'rocket_importer') THEN
        CREATE ROLE rocket_importer
            NOLOGIN
            NOINHERIT
            NOSUPERUSER
            NOCREATEDB
            NOCREATEROLE
            NOREPLICATION
            NOBYPASSRLS;
    ELSE
        ALTER ROLE rocket_importer
            NOLOGIN
            NOINHERIT
            NOSUPERUSER
            NOCREATEDB
            NOCREATEROLE
            NOREPLICATION
            NOBYPASSRLS;
    END IF;
END
$$;

-- ============================================================================
-- 2. Trigger Compatibility Without Granting Gameplay-Table Access
-- ============================================================================
-- guard_question_revisions_update() checks session_questions & question_reservations;
-- guard_question_answers_update() checks submissions.
-- Running these two guard triggers as SECURITY DEFINER (with fixed search_path
-- and execution revoked from PUBLIC, anon, authenticated) allows rocket_importer
-- to promote draft revisions and pending answer mappings without granting it SELECT
-- on gameplay/runtime tables.

ALTER FUNCTION public.guard_question_revisions_update()
    SECURITY DEFINER SET search_path = pg_catalog, public;

ALTER FUNCTION public.guard_question_answers_update()
    SECURITY DEFINER SET search_path = pg_catalog, public;

-- ============================================================================
-- 3. Least-Privilege Schema & Table Grants for rocket_importer
-- ============================================================================
-- Only content, provenance, scoring, and daily-puzzle tables are accessible.
-- No DELETE/TRUNCATE grants; zero access to players, player_credentials,
-- game_sessions, session_questions, submissions, question_reservations, or
-- idempotency_records.

GRANT USAGE ON SCHEMA public TO rocket_importer;

GRANT SELECT, INSERT, UPDATE ON public.data_sources TO rocket_importer;
GRANT SELECT, INSERT, UPDATE ON public.entities TO rocket_importer;
GRANT SELECT, INSERT, UPDATE ON public.questions TO rocket_importer;
GRANT SELECT, INSERT, UPDATE ON public.question_revisions TO rocket_importer;
GRANT SELECT, INSERT, UPDATE ON public.accepted_aliases TO rocket_importer;
GRANT SELECT, INSERT, UPDATE ON public.question_answers TO rocket_importer;
GRANT SELECT, INSERT, UPDATE ON public.score_versions TO rocket_importer;
GRANT SELECT, INSERT, UPDATE ON public.rarity_scores TO rocket_importer;
GRANT SELECT, INSERT, UPDATE ON public.daily_puzzles TO rocket_importer;
GRANT SELECT, INSERT, UPDATE ON public.puzzle_questions TO rocket_importer;

-- Explicitly ensure zero privileges on player & runtime gameplay tables
REVOKE ALL ON public.players FROM rocket_importer;
REVOKE ALL ON public.player_credentials FROM rocket_importer;
REVOKE ALL ON public.game_sessions FROM rocket_importer;
REVOKE ALL ON public.question_reservations FROM rocket_importer;
REVOKE ALL ON public.session_questions FROM rocket_importer;
REVOKE ALL ON public.submissions FROM rocket_importer;
REVOKE ALL ON public.idempotency_records FROM rocket_importer;

-- ============================================================================
-- 4. Scoped RLS Policies for rocket_importer (10 Content & Scoring Tables Only)
-- ============================================================================

CREATE POLICY rocket_importer_rw_data_sources
    ON public.data_sources FOR ALL TO rocket_importer USING (true) WITH CHECK (true);
CREATE POLICY rocket_importer_rw_entities
    ON public.entities FOR ALL TO rocket_importer USING (true) WITH CHECK (true);
CREATE POLICY rocket_importer_rw_questions
    ON public.questions FOR ALL TO rocket_importer USING (true) WITH CHECK (true);
CREATE POLICY rocket_importer_rw_question_revisions
    ON public.question_revisions FOR ALL TO rocket_importer USING (true) WITH CHECK (true);
CREATE POLICY rocket_importer_rw_accepted_aliases
    ON public.accepted_aliases FOR ALL TO rocket_importer USING (true) WITH CHECK (true);
CREATE POLICY rocket_importer_rw_question_answers
    ON public.question_answers FOR ALL TO rocket_importer USING (true) WITH CHECK (true);
CREATE POLICY rocket_importer_rw_score_versions
    ON public.score_versions FOR ALL TO rocket_importer USING (true) WITH CHECK (true);
CREATE POLICY rocket_importer_rw_rarity_scores
    ON public.rarity_scores FOR ALL TO rocket_importer USING (true) WITH CHECK (true);
CREATE POLICY rocket_importer_rw_daily_puzzles
    ON public.daily_puzzles FOR ALL TO rocket_importer USING (true) WITH CHECK (true);
CREATE POLICY rocket_importer_rw_puzzle_questions
    ON public.puzzle_questions FOR ALL TO rocket_importer USING (true) WITH CHECK (true);
