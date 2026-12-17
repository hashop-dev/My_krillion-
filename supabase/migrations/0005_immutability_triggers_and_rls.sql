-- Migration 0005: Immutability triggers, published daily puzzle validation,
-- dedicated rocket_api role, defense-in-depth RLS policies, and function hardening.
-- Follows approved Milestone 1 specification in DATABASE_SCHEMA.md.

-- ============================================================================
-- 1. Question & Revision Immutability (questions, question_revisions)
-- ============================================================================

CREATE OR REPLACE FUNCTION public.block_historical_record_delete()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $$
BEGIN
    RAISE EXCEPTION 'Deleting rows from % is prohibited; use status/approval retirement instead', TG_TABLE_NAME
        USING ERRCODE = 'restrict_violation';
END;
$$;

CREATE OR REPLACE FUNCTION public.guard_questions_update()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $$
BEGIN
    IF NEW.question_id IS DISTINCT FROM OLD.question_id
       OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
        RAISE EXCEPTION 'Immutable identity fields of questions cannot be modified'
            USING ERRCODE = 'check_violation';
    END IF;

    IF OLD.status = 'approved' AND NEW.status = 'draft' THEN
        RAISE EXCEPTION 'Approved question cannot revert to draft'
            USING ERRCODE = 'check_violation';
    ELSIF OLD.status = 'retired' AND NEW.status IS DISTINCT FROM 'retired' THEN
        RAISE EXCEPTION 'Retired question cannot transition to %', NEW.status
            USING ERRCODE = 'check_violation';
    END IF;

    IF OLD.current_revision IS NOT NULL
       AND NEW.current_revision IS DISTINCT FROM OLD.current_revision
       AND (NEW.current_revision IS NULL OR NEW.current_revision < OLD.current_revision) THEN
        RAISE EXCEPTION 'questions.current_revision can only advance monotonically'
            USING ERRCODE = 'check_violation';
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER questions_block_delete_trg
    BEFORE DELETE ON public.questions
    FOR EACH ROW
    EXECUTE FUNCTION public.block_historical_record_delete();

CREATE TRIGGER questions_guard_update_trg
    BEFORE UPDATE ON public.questions
    FOR EACH ROW
    EXECUTE FUNCTION public.guard_questions_update();

CREATE OR REPLACE FUNCTION public.guard_question_revisions_update()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_is_referenced boolean;
BEGIN
    IF NEW.question_id IS DISTINCT FROM OLD.question_id
       OR NEW.revision IS DISTINCT FROM OLD.revision
       OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
        RAISE EXCEPTION 'Immutable identity fields of question_revisions cannot be modified'
            USING ERRCODE = 'check_violation';
    END IF;

    SELECT (
        EXISTS (
            SELECT 1 FROM public.puzzle_questions pq
            WHERE pq.question_id = OLD.question_id AND pq.question_revision = OLD.revision
        )
        OR EXISTS (
            SELECT 1 FROM public.session_questions sq
            WHERE sq.question_id = OLD.question_id AND sq.question_revision = OLD.revision
        )
        OR EXISTS (
            SELECT 1 FROM public.question_reservations qr
            WHERE qr.question_id = OLD.question_id AND qr.question_revision = OLD.revision
        )
    ) INTO v_is_referenced;

    IF OLD.approved_at IS NOT NULL OR v_is_referenced THEN
        RAISE EXCEPTION 'Approved or referenced question_revisions (question_id=%, revision=%) are immutable; create a new revision instead',
            OLD.question_id, OLD.revision
            USING ERRCODE = 'check_violation';
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER question_revisions_block_delete_trg
    BEFORE DELETE ON public.question_revisions
    FOR EACH ROW
    EXECUTE FUNCTION public.block_historical_record_delete();

CREATE TRIGGER question_revisions_guard_update_trg
    BEFORE UPDATE ON public.question_revisions
    FOR EACH ROW
    EXECUTE FUNCTION public.guard_question_revisions_update();

-- ============================================================================
-- 2. Entities, Accepted Aliases, and Question-Answer Mapping Protection
-- ============================================================================

CREATE OR REPLACE FUNCTION public.guard_entities_update()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_is_referenced boolean;
BEGIN
    IF NEW.entity_id IS DISTINCT FROM OLD.entity_id
       OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
        RAISE EXCEPTION 'Immutable identity fields of entities cannot be modified'
            USING ERRCODE = 'check_violation';
    END IF;

    SELECT (
        EXISTS (
            SELECT 1 FROM public.question_answers qa
            WHERE qa.entity_id = OLD.entity_id
              AND qa.approval_status IN ('approved', 'retired')
        )
        OR EXISTS (
            SELECT 1 FROM public.accepted_aliases aa
            WHERE aa.entity_id = OLD.entity_id
              AND aa.approval_status IN ('approved', 'retired')
        )
    ) INTO v_is_referenced;

    IF v_is_referenced AND (
        NEW.entity_type IS DISTINCT FROM OLD.entity_type
        OR NEW.canonical_label IS DISTINCT FROM OLD.canonical_label
        OR NEW.locale IS DISTINCT FROM OLD.locale
        OR NEW.external_ids IS DISTINCT FROM OLD.external_ids
    ) THEN
        RAISE EXCEPTION 'Entity % referenced by approved/retired aliases or mappings cannot be mutated in place; retire it instead',
            OLD.entity_id
            USING ERRCODE = 'check_violation';
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER entities_block_delete_trg
    BEFORE DELETE ON public.entities
    FOR EACH ROW
    EXECUTE FUNCTION public.block_historical_record_delete();

CREATE TRIGGER entities_guard_update_trg
    BEFORE UPDATE ON public.entities
    FOR EACH ROW
    EXECUTE FUNCTION public.guard_entities_update();

CREATE OR REPLACE FUNCTION public.guard_accepted_aliases_update()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $$
BEGIN
    IF NEW.alias_id IS DISTINCT FROM OLD.alias_id
       OR NEW.entity_id IS DISTINCT FROM OLD.entity_id THEN
        RAISE EXCEPTION 'Immutable identity fields of accepted_aliases cannot be modified'
            USING ERRCODE = 'check_violation';
    END IF;

    IF OLD.approval_status = 'retired' AND NEW.approval_status IS DISTINCT FROM 'retired' THEN
        RAISE EXCEPTION 'Retired alias cannot transition to %', NEW.approval_status
            USING ERRCODE = 'check_violation';
    END IF;

    IF OLD.approval_status IN ('approved', 'retired') AND (
        NEW.alias_text IS DISTINCT FROM OLD.alias_text
        OR NEW.normalized_alias IS DISTINCT FROM OLD.normalized_alias
        OR NEW.locale IS DISTINCT FROM OLD.locale
        OR NEW.alias_type IS DISTINCT FROM OLD.alias_type
        OR NEW.source_id IS DISTINCT FROM OLD.source_id
        OR NEW.approved_by IS DISTINCT FROM OLD.approved_by
        OR NEW.approved_at IS DISTINCT FROM OLD.approved_at
    ) THEN
        RAISE EXCEPTION 'Approved or retired accepted_aliases row (%) cannot be mutated in place; retire and add a new row instead',
            OLD.alias_id
            USING ERRCODE = 'check_violation';
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER accepted_aliases_block_delete_trg
    BEFORE DELETE ON public.accepted_aliases
    FOR EACH ROW
    EXECUTE FUNCTION public.block_historical_record_delete();

CREATE TRIGGER accepted_aliases_guard_update_trg
    BEFORE UPDATE ON public.accepted_aliases
    FOR EACH ROW
    EXECUTE FUNCTION public.guard_accepted_aliases_update();

CREATE OR REPLACE FUNCTION public.guard_question_answers_update()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_is_referenced boolean;
BEGIN
    IF NEW.mapping_id IS DISTINCT FROM OLD.mapping_id
       OR NEW.question_id IS DISTINCT FROM OLD.question_id
       OR NEW.question_revision IS DISTINCT FROM OLD.question_revision
       OR NEW.entity_id IS DISTINCT FROM OLD.entity_id THEN
        RAISE EXCEPTION 'Immutable identity fields of question_answers cannot be modified'
            USING ERRCODE = 'check_violation';
    END IF;

    IF OLD.approval_status = 'retired' AND NEW.approval_status IS DISTINCT FROM 'retired' THEN
        RAISE EXCEPTION 'Retired question_answers mapping cannot transition to %', NEW.approval_status
            USING ERRCODE = 'check_violation';
    END IF;

    SELECT (
        EXISTS (SELECT 1 FROM public.rarity_scores rs WHERE rs.mapping_id = OLD.mapping_id)
        OR EXISTS (SELECT 1 FROM public.submissions s WHERE s.matched_mapping_id = OLD.mapping_id)
    ) INTO v_is_referenced;

    IF (OLD.approval_status IN ('approved', 'retired') OR v_is_referenced) AND (
        NEW.evidence IS DISTINCT FROM OLD.evidence
        OR NEW.approved_by IS DISTINCT FROM OLD.approved_by
        OR NEW.approved_at IS DISTINCT FROM OLD.approved_at
    ) THEN
        RAISE EXCEPTION 'Approved, retired, or referenced question_answers row (%) cannot be mutated in place; retire instead',
            OLD.mapping_id
            USING ERRCODE = 'check_violation';
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER question_answers_block_delete_trg
    BEFORE DELETE ON public.question_answers
    FOR EACH ROW
    EXECUTE FUNCTION public.block_historical_record_delete();

CREATE TRIGGER question_answers_guard_update_trg
    BEFORE UPDATE ON public.question_answers
    FOR EACH ROW
    EXECUTE FUNCTION public.guard_question_answers_update();

-- ============================================================================
-- 3. Scoring Immutability (score_versions, rarity_scores)
-- ============================================================================

CREATE OR REPLACE FUNCTION public.guard_score_versions_update()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $$
BEGIN
    IF NEW.score_version_id IS DISTINCT FROM OLD.score_version_id
       OR NEW.mode IS DISTINCT FROM OLD.mode
       OR NEW.version_number IS DISTINCT FROM OLD.version_number
       OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
        RAISE EXCEPTION 'Immutable identity fields of score_versions cannot be modified'
            USING ERRCODE = 'check_violation';
    END IF;

    IF OLD.status = 'active' AND NEW.status NOT IN ('active', 'frozen', 'retired') THEN
        RAISE EXCEPTION 'Invalid score_versions status transition from active to %', NEW.status
            USING ERRCODE = 'check_violation';
    ELSIF OLD.status = 'frozen' AND NEW.status NOT IN ('frozen', 'retired') THEN
        RAISE EXCEPTION 'Invalid score_versions status transition from frozen to %', NEW.status
            USING ERRCODE = 'check_violation';
    ELSIF OLD.status = 'retired' AND NEW.status IS DISTINCT FROM 'retired' THEN
        RAISE EXCEPTION 'Retired score_version cannot transition to %', NEW.status
            USING ERRCODE = 'check_violation';
    END IF;

    IF OLD.status IN ('active', 'frozen', 'retired') AND (
        NEW.tier_config IS DISTINCT FROM OLD.tier_config
        OR NEW.published_at IS DISTINCT FROM OLD.published_at
    ) THEN
        RAISE EXCEPTION 'Active, frozen, or retired score_versions (%) cannot modify tier_config or published_at',
            OLD.score_version_id
            USING ERRCODE = 'check_violation';
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER score_versions_block_delete_trg
    BEFORE DELETE ON public.score_versions
    FOR EACH ROW
    EXECUTE FUNCTION public.block_historical_record_delete();

CREATE TRIGGER score_versions_guard_update_trg
    BEFORE UPDATE ON public.score_versions
    FOR EACH ROW
    EXECUTE FUNCTION public.guard_score_versions_update();

CREATE OR REPLACE FUNCTION public.guard_rarity_scores_write()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_target_version_id uuid;
    v_version_status text;
BEGIN
    IF TG_OP = 'DELETE' THEN
        v_target_version_id := OLD.score_version_id;
    ELSE
        v_target_version_id := NEW.score_version_id;
    END IF;

    IF TG_OP = 'UPDATE' THEN
        IF NEW.rarity_score_id IS DISTINCT FROM OLD.rarity_score_id
           OR NEW.mapping_id IS DISTINCT FROM OLD.mapping_id
           OR NEW.score_version_id IS DISTINCT FROM OLD.score_version_id
           OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
            RAISE EXCEPTION 'Immutable identity fields of rarity_scores cannot be modified'
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;

    SELECT sv.status
    INTO v_version_status
    FROM public.score_versions sv
    WHERE sv.score_version_id = v_target_version_id;

    IF v_version_status IN ('active', 'frozen', 'retired') THEN
        IF TG_OP = 'DELETE' THEN
            RAISE EXCEPTION 'Cannot delete rarity_scores for % score_version %', v_version_status, v_target_version_id
                USING ERRCODE = 'restrict_violation';
        ELSE
            RAISE EXCEPTION 'Cannot modify or insert rarity_scores for % score_version %; create a new draft score_version',
                v_version_status, v_target_version_id
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;

    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER rarity_scores_guard_write_trg
    BEFORE INSERT OR UPDATE OR DELETE ON public.rarity_scores
    FOR EACH ROW
    EXECUTE FUNCTION public.guard_rarity_scores_write();

-- ============================================================================
-- 4. Published Daily Puzzle Immutability & 7-Question Validation
-- ============================================================================

CREATE OR REPLACE FUNCTION public.guard_daily_puzzles_update()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $$
BEGIN
    IF NEW.daily_puzzle_id IS DISTINCT FROM OLD.daily_puzzle_id
       OR NEW.puzzle_date IS DISTINCT FROM OLD.puzzle_date
       OR NEW.mode IS DISTINCT FROM OLD.mode THEN
        RAISE EXCEPTION 'Immutable identity fields of daily_puzzles cannot be modified'
            USING ERRCODE = 'check_violation';
    END IF;

    IF OLD.status = 'published' AND NEW.status NOT IN ('published', 'retired') THEN
        RAISE EXCEPTION 'Published daily puzzle cannot revert to %', NEW.status
            USING ERRCODE = 'check_violation';
    ELSIF OLD.status = 'retired' AND NEW.status IS DISTINCT FROM 'retired' THEN
        RAISE EXCEPTION 'Retired daily puzzle cannot transition to %', NEW.status
            USING ERRCODE = 'check_violation';
    END IF;

    IF OLD.status IN ('published', 'retired') AND (
        NEW.score_version_id IS DISTINCT FROM OLD.score_version_id
        OR NEW.rules_version IS DISTINCT FROM OLD.rules_version
        OR NEW.published_at IS DISTINCT FROM OLD.published_at
        OR NEW.content_hash IS DISTINCT FROM OLD.content_hash
    ) THEN
        RAISE EXCEPTION 'Published or retired daily puzzle (%) cannot be modified', OLD.daily_puzzle_id
            USING ERRCODE = 'check_violation';
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER daily_puzzles_block_delete_trg
    BEFORE DELETE ON public.daily_puzzles
    FOR EACH ROW
    EXECUTE FUNCTION public.block_historical_record_delete();

CREATE TRIGGER daily_puzzles_guard_update_trg
    BEFORE UPDATE ON public.daily_puzzles
    FOR EACH ROW
    EXECUTE FUNCTION public.guard_daily_puzzles_update();

CREATE OR REPLACE FUNCTION public.guard_puzzle_questions_write()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_puzzle_id uuid;
    v_puzzle_status text;
BEGIN
    IF TG_OP = 'DELETE' THEN
        v_puzzle_id := OLD.daily_puzzle_id;
    ELSE
        v_puzzle_id := NEW.daily_puzzle_id;
    END IF;

    IF TG_OP = 'UPDATE' AND NEW.daily_puzzle_id IS DISTINCT FROM OLD.daily_puzzle_id THEN
        SELECT dp.status INTO v_puzzle_status
        FROM public.daily_puzzles dp
        WHERE dp.daily_puzzle_id = OLD.daily_puzzle_id;

        IF v_puzzle_status IN ('published', 'retired') THEN
            RAISE EXCEPTION 'Cannot move puzzle_questions out of published/retired daily puzzle %', OLD.daily_puzzle_id
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;

    SELECT dp.status
    INTO v_puzzle_status
    FROM public.daily_puzzles dp
    WHERE dp.daily_puzzle_id = v_puzzle_id;

    IF v_puzzle_status IN ('published', 'retired') THEN
        IF TG_OP = 'DELETE' THEN
            RAISE EXCEPTION 'Cannot delete puzzle_questions from % daily puzzle %', v_puzzle_status, v_puzzle_id
                USING ERRCODE = 'restrict_violation';
        ELSE
            RAISE EXCEPTION 'Cannot insert or modify puzzle_questions for % daily puzzle %', v_puzzle_status, v_puzzle_id
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;

    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER puzzle_questions_guard_write_trg
    BEFORE INSERT OR UPDATE OR DELETE ON public.puzzle_questions
    FOR EACH ROW
    EXECUTE FUNCTION public.guard_puzzle_questions_write();

-- Deferred constraint trigger: a daily puzzle cannot exist as 'published' without
-- exactly 7 distinct approved question revisions covering positions 1..7.
CREATE OR REPLACE FUNCTION public.validate_published_daily_puzzle()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_row_count integer;
    v_distinct_positions integer;
    v_distinct_questions integer;
    v_min_pos smallint;
    v_max_pos smallint;
    v_approved_count integer;
BEGIN
    SELECT
        count(*),
        count(DISTINCT pq.position),
        count(DISTINCT pq.question_id),
        min(pq.position),
        max(pq.position),
        count(*) FILTER (
            WHERE q.status = 'approved'
              AND qr.approved_at IS NOT NULL
        )
    INTO
        v_row_count,
        v_distinct_positions,
        v_distinct_questions,
        v_min_pos,
        v_max_pos,
        v_approved_count
    FROM public.puzzle_questions pq
    JOIN public.questions q
      ON q.question_id = pq.question_id
    JOIN public.question_revisions qr
      ON qr.question_id = pq.question_id
     AND qr.revision = pq.question_revision
    WHERE pq.daily_puzzle_id = NEW.daily_puzzle_id;

    IF v_row_count <> 7
       OR v_distinct_positions <> 7
       OR v_distinct_questions <> 7
       OR v_min_pos <> 1
       OR v_max_pos <> 7
       OR v_approved_count <> 7 THEN
        RAISE EXCEPTION
            'Publishing daily_puzzle % requires 7 distinct approved question revisions at positions 1..7 (found count=%, distinct_pos=%, distinct_q=%, approved=%)',
            NEW.daily_puzzle_id, v_row_count, v_distinct_positions, v_distinct_questions, v_approved_count
            USING ERRCODE = 'check_violation';
    END IF;

    RETURN NULL;
END;
$$;

CREATE CONSTRAINT TRIGGER daily_puzzles_require_seven_questions_trg
    AFTER INSERT OR UPDATE ON public.daily_puzzles
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW
    WHEN (NEW.status = 'published')
    EXECUTE FUNCTION public.validate_published_daily_puzzle();

-- ============================================================================
-- 5. Dedicated rocket_api Role (NOLOGIN, NOBYPASSRLS, No Hardcoded Password)
-- ============================================================================
-- Out-of-band credential provisioning (never store passwords in migrations):
--   ALTER ROLE rocket_api WITH LOGIN PASSWORD '<environment_secret>';
-- The Express backend connects via server/.env DATABASE_URL as rocket_api.

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'rocket_api') THEN
        CREATE ROLE rocket_api
            NOLOGIN
            NOINHERIT
            NOSUPERUSER
            NOCREATEDB
            NOCREATEROLE
            NOREPLICATION
            NOBYPASSRLS;
    ELSE
        ALTER ROLE rocket_api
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
-- 6. Function Security Hardening (Search Path + Privilege Restrictions)
-- ============================================================================

-- Harden Migration 0004 functions with fixed search_path and SECURITY INVOKER
ALTER FUNCTION public.enforce_unlimited_session_question_reservation()
    SECURITY INVOKER SET search_path = pg_catalog, public;
ALTER FUNCTION public.enforce_reservation_has_session_question()
    SECURITY INVOKER SET search_path = pg_catalog, public;
ALTER FUNCTION public.block_reservation_or_session_question_delete()
    SECURITY INVOKER SET search_path = pg_catalog, public;
ALTER FUNCTION public.guard_question_reservations_update()
    SECURITY INVOKER SET search_path = pg_catalog, public;
ALTER FUNCTION public.guard_session_questions_update()
    SECURITY INVOKER SET search_path = pg_catalog, public;
ALTER FUNCTION public.block_idempotency_records_delete()
    SECURITY INVOKER SET search_path = pg_catalog, public;
ALTER FUNCTION public.guard_idempotency_records_update()
    SECURITY INVOKER SET search_path = pg_catalog, public;
ALTER FUNCTION public.claim_idempotency_key(uuid, text, uuid, text, interval)
    SECURITY INVOKER SET search_path = pg_catalog, public;
ALTER FUNCTION public.complete_idempotency_key(uuid, integer, jsonb, uuid)
    SECURITY INVOKER SET search_path = pg_catalog, public;
ALTER FUNCTION public.prune_expired_idempotency_snapshots(integer)
    SECURITY INVOKER SET search_path = pg_catalog, public;

-- Restrict execution on all application/trigger functions from PUBLIC, anon, authenticated
REVOKE ALL ON FUNCTION public.block_historical_record_delete() FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.guard_questions_update() FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.guard_question_revisions_update() FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.guard_entities_update() FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.guard_accepted_aliases_update() FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.guard_question_answers_update() FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.guard_score_versions_update() FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.guard_rarity_scores_write() FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.guard_daily_puzzles_update() FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.guard_puzzle_questions_write() FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.validate_published_daily_puzzle() FROM PUBLIC, anon, authenticated;

REVOKE ALL ON FUNCTION public.enforce_unlimited_session_question_reservation() FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.enforce_reservation_has_session_question() FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.block_reservation_or_session_question_delete() FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.guard_question_reservations_update() FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.guard_session_questions_update() FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.block_idempotency_records_delete() FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.guard_idempotency_records_update() FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.claim_idempotency_key(uuid, text, uuid, text, interval) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.complete_idempotency_key(uuid, integer, jsonb, uuid) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.prune_expired_idempotency_snapshots(integer) FROM PUBLIC, anon, authenticated;

-- Grant EXECUTE to rocket_api only for the 3 idempotency functions
GRANT EXECUTE ON FUNCTION public.claim_idempotency_key(uuid, text, uuid, text, interval) TO rocket_api;
GRANT EXECUTE ON FUNCTION public.complete_idempotency_key(uuid, integer, jsonb, uuid) TO rocket_api;
GRANT EXECUTE ON FUNCTION public.prune_expired_idempotency_snapshots(integer) TO rocket_api;

-- ============================================================================
-- 7. Table Privileges and Defense-in-Depth RLS Policies (All 17 Tables)
-- ============================================================================

-- Re-assert RLS enabled across all 17 tables
ALTER TABLE public.players ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.player_credentials ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.data_sources ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.questions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.question_revisions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.entities ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.accepted_aliases ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.question_answers ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.score_versions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.rarity_scores ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.daily_puzzles ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.puzzle_questions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.game_sessions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.question_reservations ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.session_questions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.submissions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.idempotency_records ENABLE ROW LEVEL SECURITY;

-- Ensure zero privileges for PUBLIC, anon, and authenticated on all 17 tables
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM PUBLIC, anon, authenticated;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM PUBLIC, anon, authenticated;

-- Least-privilege schema and table grants for rocket_api
GRANT USAGE ON SCHEMA public TO rocket_api;

-- Read-only content, provenance, scoring, and daily puzzle tables for rocket_api
GRANT SELECT ON public.data_sources TO rocket_api;
GRANT SELECT ON public.questions TO rocket_api;
GRANT SELECT ON public.question_revisions TO rocket_api;
GRANT SELECT ON public.entities TO rocket_api;
GRANT SELECT ON public.accepted_aliases TO rocket_api;
GRANT SELECT ON public.question_answers TO rocket_api;
GRANT SELECT ON public.score_versions TO rocket_api;
GRANT SELECT ON public.rarity_scores TO rocket_api;
GRANT SELECT ON public.daily_puzzles TO rocket_api;
GRANT SELECT ON public.puzzle_questions TO rocket_api;

-- Runtime gameplay & identity tables for rocket_api (no DELETE/TRUNCATE)
GRANT SELECT, INSERT, UPDATE ON public.players TO rocket_api;
GRANT SELECT, INSERT, UPDATE ON public.player_credentials TO rocket_api;
GRANT SELECT, INSERT, UPDATE ON public.game_sessions TO rocket_api;
GRANT SELECT, INSERT, UPDATE ON public.question_reservations TO rocket_api;
GRANT SELECT, INSERT, UPDATE ON public.session_questions TO rocket_api;
GRANT SELECT, INSERT, UPDATE ON public.submissions TO rocket_api;
GRANT SELECT, INSERT, UPDATE ON public.idempotency_records TO rocket_api;

-- Explicit RLS policies scoped strictly TO rocket_api
CREATE POLICY rocket_api_select_data_sources
    ON public.data_sources FOR SELECT TO rocket_api USING (true);
CREATE POLICY rocket_api_select_questions
    ON public.questions FOR SELECT TO rocket_api USING (true);
CREATE POLICY rocket_api_select_question_revisions
    ON public.question_revisions FOR SELECT TO rocket_api USING (true);
CREATE POLICY rocket_api_select_entities
    ON public.entities FOR SELECT TO rocket_api USING (true);
CREATE POLICY rocket_api_select_accepted_aliases
    ON public.accepted_aliases FOR SELECT TO rocket_api USING (true);
CREATE POLICY rocket_api_select_question_answers
    ON public.question_answers FOR SELECT TO rocket_api USING (true);
CREATE POLICY rocket_api_select_score_versions
    ON public.score_versions FOR SELECT TO rocket_api USING (true);
CREATE POLICY rocket_api_select_rarity_scores
    ON public.rarity_scores FOR SELECT TO rocket_api USING (true);
CREATE POLICY rocket_api_select_daily_puzzles
    ON public.daily_puzzles FOR SELECT TO rocket_api USING (true);
CREATE POLICY rocket_api_select_puzzle_questions
    ON public.puzzle_questions FOR SELECT TO rocket_api USING (true);

CREATE POLICY rocket_api_rw_players
    ON public.players FOR ALL TO rocket_api USING (true) WITH CHECK (true);
CREATE POLICY rocket_api_rw_player_credentials
    ON public.player_credentials FOR ALL TO rocket_api USING (true) WITH CHECK (true);
CREATE POLICY rocket_api_rw_game_sessions
    ON public.game_sessions FOR ALL TO rocket_api USING (true) WITH CHECK (true);
CREATE POLICY rocket_api_rw_question_reservations
    ON public.question_reservations FOR ALL TO rocket_api USING (true) WITH CHECK (true);
CREATE POLICY rocket_api_rw_session_questions
    ON public.session_questions FOR ALL TO rocket_api USING (true) WITH CHECK (true);
CREATE POLICY rocket_api_rw_submissions
    ON public.submissions FOR ALL TO rocket_api USING (true) WITH CHECK (true);
CREATE POLICY rocket_api_rw_idempotency_records
    ON public.idempotency_records FOR ALL TO rocket_api USING (true) WITH CHECK (true);
