-- Migration 0004: Game sessions, permanent reservations, session questions, submissions,
-- deferred circular/bidirectional FKs and triggers, timer invariants, and atomic idempotency tombstones.
-- Follows approved Milestone 1 specification in DATABASE_SCHEMA.md.
-- Note: rocket_api role, grants, and backend RLS policies remain scheduled for Migration 0005.

-- A. game_sessions
CREATE TABLE public.game_sessions (
    session_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    player_id uuid NOT NULL,
    mode text NOT NULL,
    daily_puzzle_id uuid NULL,
    score_version_id uuid NOT NULL,
    status text NOT NULL DEFAULT 'active',
    started_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    completed_at timestamptz NULL,
    total_score integer NOT NULL DEFAULT 0,
    CONSTRAINT game_sessions_player_id_fkey
        FOREIGN KEY (player_id)
        REFERENCES public.players (player_id)
        ON DELETE RESTRICT,
    CONSTRAINT game_sessions_mode_chk
        CHECK (mode IN ('unlimited', 'daily')),
    CONSTRAINT game_sessions_status_chk
        CHECK (status IN ('active', 'completed', 'abandoned')),
    CONSTRAINT game_sessions_mode_daily_puzzle_chk
        CHECK (
            (mode = 'daily' AND daily_puzzle_id IS NOT NULL)
            OR (mode = 'unlimited' AND daily_puzzle_id IS NULL)
        ),
    CONSTRAINT game_sessions_completed_at_chk
        CHECK ((status = 'completed') = (completed_at IS NOT NULL)),
    CONSTRAINT game_sessions_total_score_non_negative_chk
        CHECK (total_score >= 0),
    CONSTRAINT game_sessions_id_mode_key
        UNIQUE (session_id, mode),
    CONSTRAINT game_sessions_id_daily_puzzle_key
        UNIQUE (session_id, daily_puzzle_id),
    CONSTRAINT game_sessions_score_version_mode_fkey
        FOREIGN KEY (score_version_id, mode)
        REFERENCES public.score_versions (score_version_id, mode)
        ON DELETE RESTRICT,
    CONSTRAINT game_sessions_daily_puzzle_score_fkey
        FOREIGN KEY (daily_puzzle_id, score_version_id)
        REFERENCES public.daily_puzzles (daily_puzzle_id, score_version_id)
        ON DELETE RESTRICT
);

CREATE INDEX game_sessions_player_started_idx
    ON public.game_sessions (player_id, started_at DESC);

CREATE INDEX game_sessions_status_started_idx
    ON public.game_sessions (status, started_at);

CREATE INDEX game_sessions_daily_puzzle_id_idx
    ON public.game_sessions (daily_puzzle_id);

-- B. question_reservations (unlimited mode only; permanent global uniqueness on question_id)
CREATE TABLE public.question_reservations (
    question_id uuid PRIMARY KEY,
    session_id uuid NOT NULL,
    mode text NOT NULL DEFAULT 'unlimited',
    question_revision integer NOT NULL,
    reserved_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    reservation_status text NOT NULL DEFAULT 'reserved',
    reason text NULL,
    CONSTRAINT question_reservations_question_id_fkey
        FOREIGN KEY (question_id)
        REFERENCES public.questions (question_id)
        ON DELETE RESTRICT,
    CONSTRAINT question_reservations_mode_unlimited_chk
        CHECK (mode = 'unlimited'),
    CONSTRAINT question_reservations_status_chk
        CHECK (reservation_status IN ('reserved', 'consumed', 'abandoned')),
    CONSTRAINT question_reservations_session_mode_fkey
        FOREIGN KEY (session_id, mode)
        REFERENCES public.game_sessions (session_id, mode)
        ON DELETE RESTRICT,
    CONSTRAINT question_reservations_question_revision_fkey
        FOREIGN KEY (question_id, question_revision)
        REFERENCES public.question_revisions (question_id, revision)
        ON DELETE RESTRICT,
    CONSTRAINT question_reservations_session_q_rev_key
        UNIQUE (session_id, question_id, question_revision)
);

CREATE INDEX question_reservations_session_id_idx
    ON public.question_reservations (session_id);

CREATE INDEX question_reservations_reserved_at_idx
    ON public.question_reservations (reserved_at);

CREATE INDEX question_reservations_status_idx
    ON public.question_reservations (reservation_status);

-- C. session_questions (position 1 starts active; positions 2..7 start pending with NULL timestamps)
CREATE TABLE public.session_questions (
    session_question_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id uuid NOT NULL,
    mode text NOT NULL,
    daily_puzzle_id uuid NULL,
    position smallint NOT NULL,
    question_id uuid NOT NULL,
    question_revision integer NOT NULL,
    started_at timestamptz NULL,
    deadline_at timestamptz NULL,
    resolved_at timestamptz NULL,
    state text NOT NULL DEFAULT 'pending',
    score_awarded integer NOT NULL DEFAULT 0,
    winning_submission_id uuid NULL,
    CONSTRAINT session_questions_mode_chk
        CHECK (mode IN ('unlimited', 'daily')),
    CONSTRAINT session_questions_position_range_chk
        CHECK (position BETWEEN 1 AND 7),
    CONSTRAINT session_questions_state_chk
        CHECK (state IN ('pending', 'active', 'correct', 'timed_out')),
    CONSTRAINT session_questions_score_non_negative_chk
        CHECK (score_awarded >= 0),
    CONSTRAINT session_questions_mode_daily_puzzle_chk
        CHECK (
            (mode = 'daily' AND daily_puzzle_id IS NOT NULL)
            OR (mode = 'unlimited' AND daily_puzzle_id IS NULL)
        ),
    CONSTRAINT session_questions_state_timer_invariant_chk
        CHECK (
            (state = 'pending'   AND started_at IS NULL     AND deadline_at IS NULL     AND resolved_at IS NULL     AND score_awarded = 0 AND winning_submission_id IS NULL)
            OR
            (state = 'active'    AND started_at IS NOT NULL AND deadline_at IS NOT NULL AND deadline_at > started_at AND resolved_at IS NULL     AND winning_submission_id IS NULL)
            OR
            (state = 'correct'   AND started_at IS NOT NULL AND deadline_at IS NOT NULL AND deadline_at > started_at AND resolved_at IS NOT NULL AND winning_submission_id IS NOT NULL)
            OR
            (state = 'timed_out' AND started_at IS NOT NULL AND deadline_at IS NOT NULL AND deadline_at > started_at AND resolved_at IS NOT NULL AND score_awarded = 0 AND winning_submission_id IS NULL)
        ),
    CONSTRAINT session_questions_session_position_key
        UNIQUE (session_id, position),
    CONSTRAINT session_questions_session_question_key
        UNIQUE (session_id, question_id),
    CONSTRAINT session_questions_winning_submission_key
        UNIQUE (winning_submission_id),
    CONSTRAINT session_questions_session_mode_fkey
        FOREIGN KEY (session_id, mode)
        REFERENCES public.game_sessions (session_id, mode)
        ON DELETE RESTRICT,
    CONSTRAINT session_questions_session_daily_puzzle_fkey
        FOREIGN KEY (session_id, daily_puzzle_id)
        REFERENCES public.game_sessions (session_id, daily_puzzle_id)
        ON DELETE RESTRICT,
    CONSTRAINT session_questions_puzzle_question_fkey
        FOREIGN KEY (daily_puzzle_id, position, question_id, question_revision)
        REFERENCES public.puzzle_questions (daily_puzzle_id, position, question_id, question_revision)
        ON DELETE RESTRICT,
    CONSTRAINT session_questions_question_revision_fkey
        FOREIGN KEY (question_id, question_revision)
        REFERENCES public.question_revisions (question_id, revision)
        ON DELETE RESTRICT
);

CREATE UNIQUE INDEX session_questions_one_active_uidx
    ON public.session_questions (session_id)
    WHERE state = 'active';

CREATE INDEX session_questions_session_state_pos_idx
    ON public.session_questions (session_id, state, position);

CREATE INDEX session_questions_active_deadline_idx
    ON public.session_questions (deadline_at)
    WHERE state = 'active';

-- D. submissions (outcomes strictly restricted to incorrect, correct, late)
CREATE TABLE public.submissions (
    submission_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    session_question_id uuid NOT NULL,
    idempotency_key uuid NOT NULL,
    request_hash text NOT NULL,
    raw_answer text NOT NULL,
    normalized_answer text NOT NULL,
    outcome text NOT NULL,
    matched_mapping_id uuid NULL,
    points_awarded integer NOT NULL DEFAULT 0,
    received_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    response_snapshot jsonb NOT NULL,
    CONSTRAINT submissions_session_question_fkey
        FOREIGN KEY (session_question_id)
        REFERENCES public.session_questions (session_question_id)
        ON DELETE RESTRICT,
    CONSTRAINT submissions_matched_mapping_fkey
        FOREIGN KEY (matched_mapping_id)
        REFERENCES public.question_answers (mapping_id)
        ON DELETE RESTRICT,
    CONSTRAINT submissions_outcome_chk
        CHECK (outcome IN ('incorrect', 'correct', 'late')),
    CONSTRAINT submissions_points_non_negative_chk
        CHECK (points_awarded >= 0),
    CONSTRAINT submissions_correct_mapping_chk
        CHECK ((outcome = 'correct') = (matched_mapping_id IS NOT NULL)),
    CONSTRAINT submissions_question_idempotency_key
        UNIQUE (session_question_id, idempotency_key),
    CONSTRAINT submissions_question_sub_outcome_key
        UNIQUE (session_question_id, submission_id, outcome)
);

CREATE UNIQUE INDEX submissions_one_correct_uidx
    ON public.submissions (session_question_id)
    WHERE outcome = 'correct';

CREATE INDEX submissions_question_received_idx
    ON public.submissions (session_question_id, received_at);

CREATE INDEX submissions_matched_mapping_idx
    ON public.submissions (matched_mapping_id);

CREATE INDEX submissions_outcome_received_idx
    ON public.submissions (outcome, received_at);

-- Deferred circular FK binding session_questions.winning_submission_id to a 'correct' submission on the same session_question
ALTER TABLE public.session_questions
    ADD CONSTRAINT session_questions_winning_submission_fkey
        FOREIGN KEY (session_question_id, winning_submission_id, state)
        REFERENCES public.submissions (session_question_id, submission_id, outcome)
        ON DELETE RESTRICT
        DEFERRABLE INITIALLY DEFERRED;

-- E. idempotency_records (atomic claims + permanent lightweight tombstones)
CREATE TABLE public.idempotency_records (
    idempotency_record_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    player_id uuid NOT NULL,
    operation text NOT NULL,
    idempotency_key uuid NOT NULL,
    request_hash text NOT NULL,
    status text NOT NULL DEFAULT 'in_progress',
    response_status integer NULL,
    response_snapshot jsonb NULL,
    resource_id uuid NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    expires_at timestamptz NOT NULL,
    CONSTRAINT idempotency_records_player_id_fkey
        FOREIGN KEY (player_id)
        REFERENCES public.players (player_id)
        ON DELETE RESTRICT,
    CONSTRAINT idempotency_records_operation_chk
        CHECK (operation IN ('unlimited_session_create', 'daily_session_create', 'session_advance')),
    CONSTRAINT idempotency_records_status_chk
        CHECK (status IN ('in_progress', 'completed', 'expired')),
    CONSTRAINT idempotency_records_status_snapshot_chk
        CHECK (
            (status = 'in_progress' AND response_status IS NULL     AND response_snapshot IS NULL)
            OR
            (status = 'completed'   AND response_status IS NOT NULL AND response_snapshot IS NOT NULL)
            OR
            (status = 'expired'     AND response_status IS NULL     AND response_snapshot IS NULL)
        ),
    CONSTRAINT idempotency_records_expires_after_created_chk
        CHECK (expires_at > created_at),
    CONSTRAINT idempotency_records_player_op_key_key
        UNIQUE (player_id, operation, idempotency_key)
);

CREATE INDEX idempotency_records_completed_expires_idx
    ON public.idempotency_records (expires_at)
    WHERE status = 'completed';

CREATE INDEX idempotency_records_player_resource_idx
    ON public.idempotency_records (player_id, resource_id);

-- F. Bidirectional deferred reservation integrity & immutability triggers

-- 1. Forward check: every unlimited session_questions row must align 1-to-1 with question_reservations
CREATE OR REPLACE FUNCTION public.enforce_unlimited_session_question_reservation()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    IF NEW.mode = 'unlimited' THEN
        IF NOT EXISTS (
            SELECT 1
            FROM public.question_reservations qr
            WHERE qr.session_id = NEW.session_id
              AND qr.mode = 'unlimited'
              AND qr.question_id = NEW.question_id
              AND qr.question_revision = NEW.question_revision
        ) THEN
            RAISE EXCEPTION
                'Unlimited session_questions row (session_id=%, question_id=%, revision=%) requires a matching question_reservations row',
                NEW.session_id, NEW.question_id, NEW.question_revision
                USING ERRCODE = 'foreign_key_violation';
        END IF;
    END IF;
    RETURN NULL;
END;
$$;

CREATE CONSTRAINT TRIGGER session_questions_require_reservation_trg
    AFTER INSERT OR UPDATE ON public.session_questions
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW
    WHEN (NEW.mode = 'unlimited')
    EXECUTE FUNCTION public.enforce_unlimited_session_question_reservation();

-- 2. Reciprocal check: every question_reservations row must align 1-to-1 with an unlimited session_questions row
CREATE OR REPLACE FUNCTION public.enforce_reservation_has_session_question()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM public.session_questions sq
        WHERE sq.session_id = NEW.session_id
          AND sq.mode = 'unlimited'
          AND sq.question_id = NEW.question_id
          AND sq.question_revision = NEW.question_revision
    ) THEN
        RAISE EXCEPTION
            'question_reservations row (session_id=%, question_id=%, revision=%) requires a matching unlimited session_questions row',
            NEW.session_id, NEW.question_id, NEW.question_revision
            USING ERRCODE = 'foreign_key_violation';
    END IF;
    RETURN NULL;
END;
$$;

CREATE CONSTRAINT TRIGGER question_reservations_require_session_question_trg
    AFTER INSERT OR UPDATE ON public.question_reservations
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW
    EXECUTE FUNCTION public.enforce_reservation_has_session_question();

-- 3. Block DELETE on question_reservations and session_questions to prevent orphaned records
CREATE OR REPLACE FUNCTION public.block_reservation_or_session_question_delete()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'Deleting rows from % is prohibited to preserve reservation and session integrity', TG_TABLE_NAME
        USING ERRCODE = 'restrict_violation';
END;
$$;

CREATE TRIGGER question_reservations_block_delete_trg
    BEFORE DELETE ON public.question_reservations
    FOR EACH ROW
    EXECUTE FUNCTION public.block_reservation_or_session_question_delete();

CREATE TRIGGER session_questions_block_delete_trg
    BEFORE DELETE ON public.session_questions
    FOR EACH ROW
    EXECUTE FUNCTION public.block_reservation_or_session_question_delete();

-- 4. Lock question_reservations identity columns; permit only reservation_status and reason updates
CREATE OR REPLACE FUNCTION public.guard_question_reservations_update()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    IF NEW.question_id IS DISTINCT FROM OLD.question_id
       OR NEW.session_id IS DISTINCT FROM OLD.session_id
       OR NEW.mode IS DISTINCT FROM OLD.mode
       OR NEW.question_revision IS DISTINCT FROM OLD.question_revision
       OR NEW.reserved_at IS DISTINCT FROM OLD.reserved_at THEN
        RAISE EXCEPTION 'Immutable identity fields of question_reservations cannot be modified'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER question_reservations_immutability_trg
    BEFORE UPDATE ON public.question_reservations
    FOR EACH ROW
    EXECUTE FUNCTION public.guard_question_reservations_update();

-- 5. Lock session_questions identity columns, timer immutability once active, and valid state transitions
CREATE OR REPLACE FUNCTION public.guard_session_questions_update()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    IF NEW.session_question_id IS DISTINCT FROM OLD.session_question_id
       OR NEW.session_id IS DISTINCT FROM OLD.session_id
       OR NEW.mode IS DISTINCT FROM OLD.mode
       OR NEW.daily_puzzle_id IS DISTINCT FROM OLD.daily_puzzle_id
       OR NEW.position IS DISTINCT FROM OLD.position
       OR NEW.question_id IS DISTINCT FROM OLD.question_id
       OR NEW.question_revision IS DISTINCT FROM OLD.question_revision THEN
        RAISE EXCEPTION 'Immutable identity fields of session_questions cannot be modified'
            USING ERRCODE = 'check_violation';
    END IF;

    -- Valid state transitions: pending -> active -> (correct | timed_out)
    IF OLD.state = 'pending' THEN
        IF NEW.state NOT IN ('pending', 'active') THEN
            RAISE EXCEPTION 'Invalid session_questions state transition from pending to %', NEW.state
                USING ERRCODE = 'check_violation';
        END IF;
    ELSIF OLD.state = 'active' THEN
        IF NEW.state NOT IN ('active', 'correct', 'timed_out') THEN
            RAISE EXCEPTION 'Invalid session_questions state transition from active to %', NEW.state
                USING ERRCODE = 'check_violation';
        END IF;
        IF NEW.started_at IS DISTINCT FROM OLD.started_at
           OR NEW.deadline_at IS DISTINCT FROM OLD.deadline_at THEN
            RAISE EXCEPTION 'started_at and deadline_at cannot be modified once a question is active'
                USING ERRCODE = 'check_violation';
        END IF;
    ELSIF OLD.state IN ('correct', 'timed_out') THEN
        IF NEW.state IS DISTINCT FROM OLD.state
           OR NEW.started_at IS DISTINCT FROM OLD.started_at
           OR NEW.deadline_at IS DISTINCT FROM OLD.deadline_at
           OR NEW.resolved_at IS DISTINCT FROM OLD.resolved_at
           OR NEW.score_awarded IS DISTINCT FROM OLD.score_awarded
           OR NEW.winning_submission_id IS DISTINCT FROM OLD.winning_submission_id THEN
            RAISE EXCEPTION 'Terminal session_questions row (%) cannot be modified', OLD.state
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER session_questions_guard_update_trg
    BEFORE UPDATE ON public.session_questions
    FOR EACH ROW
    EXECUTE FUNCTION public.guard_session_questions_update();

-- G. Idempotency tombstone guards and atomic claim-first database functions

-- Block deletion of idempotency_records (expired keys remain permanent lightweight tombstones)
CREATE OR REPLACE FUNCTION public.block_idempotency_records_delete()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'Deleting idempotency_records is prohibited; prune expired records to status=expired instead'
        USING ERRCODE = 'restrict_violation';
END;
$$;

CREATE TRIGGER idempotency_records_block_delete_trg
    BEFORE DELETE ON public.idempotency_records
    FOR EACH ROW
    EXECUTE FUNCTION public.block_idempotency_records_delete();

-- Guard idempotency_records lifecycle transitions: in_progress -> completed -> expired
CREATE OR REPLACE FUNCTION public.guard_idempotency_records_update()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    IF NEW.idempotency_record_id IS DISTINCT FROM OLD.idempotency_record_id
       OR NEW.player_id IS DISTINCT FROM OLD.player_id
       OR NEW.operation IS DISTINCT FROM OLD.operation
       OR NEW.idempotency_key IS DISTINCT FROM OLD.idempotency_key
       OR NEW.request_hash IS DISTINCT FROM OLD.request_hash
       OR NEW.created_at IS DISTINCT FROM OLD.created_at
       OR NEW.expires_at IS DISTINCT FROM OLD.expires_at THEN
        RAISE EXCEPTION 'Immutable identity fields of idempotency_records cannot be modified'
            USING ERRCODE = 'check_violation';
    END IF;

    IF OLD.status = 'in_progress' AND NEW.status NOT IN ('in_progress', 'completed') THEN
        RAISE EXCEPTION 'Invalid idempotency_records transition from in_progress to %', NEW.status
            USING ERRCODE = 'check_violation';
    ELSIF OLD.status = 'completed' AND NEW.status NOT IN ('completed', 'expired') THEN
        RAISE EXCEPTION 'Invalid idempotency_records transition from completed to %', NEW.status
            USING ERRCODE = 'check_violation';
    ELSIF OLD.status = 'expired' THEN
        RAISE EXCEPTION 'Expired idempotency tombstone cannot be modified'
            USING ERRCODE = 'check_violation';
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER idempotency_records_guard_update_trg
    BEFORE UPDATE ON public.idempotency_records
    FOR EACH ROW
    EXECUTE FUNCTION public.guard_idempotency_records_update();

-- Atomic claim-first helper for unlimited_session_create, daily_session_create, and session_advance.
-- Must be called inside the same transaction as the guarded operation.
-- Return action values:
--   'CLAIMED'  : caller owns the in_progress claim and must execute the operation + call complete_idempotency_key
--   'REPLAY'   : identical non-expired request; return response_status + response_snapshot
--   'REUSED'   : 409 IDEMPOTENCY_KEY_REUSED (request_hash mismatch)
--   'EXPIRED'  : 409 IDEMPOTENCY_KEY_EXPIRED (expired tombstone or clock_timestamp() >= expires_at)
CREATE OR REPLACE FUNCTION public.claim_idempotency_key(
    p_player_id uuid,
    p_operation text,
    p_idempotency_key uuid,
    p_request_hash text,
    p_ttl interval DEFAULT interval '24 hours'
)
RETURNS TABLE (
    action text,
    idempotency_record_id uuid,
    response_status integer,
    response_snapshot jsonb,
    resource_id uuid
)
LANGUAGE plpgsql
AS $$
DECLARE
    v_now timestamptz;
    v_rec public.idempotency_records%ROWTYPE;
    v_claimed_id uuid;
BEGIN
    IF p_ttl <= interval '0 seconds' THEN
        RAISE EXCEPTION 'Idempotency TTL must be positive' USING ERRCODE = 'invalid_parameter_value';
    END IF;

    LOOP
        v_now := clock_timestamp();

        INSERT INTO public.idempotency_records (
            player_id,
            operation,
            idempotency_key,
            request_hash,
            status,
            created_at,
            expires_at
        )
        VALUES (
            p_player_id,
            p_operation,
            p_idempotency_key,
            p_request_hash,
            'in_progress',
            v_now,
            v_now + p_ttl
        )
        ON CONFLICT (player_id, operation, idempotency_key) DO NOTHING
        RETURNING public.idempotency_records.idempotency_record_id INTO v_claimed_id;

        IF v_claimed_id IS NOT NULL THEN
            RETURN QUERY SELECT 'CLAIMED'::text, v_claimed_id, NULL::integer, NULL::jsonb, NULL::uuid;
            RETURN;
        END IF;

        -- Another transaction inserted or owns the row; lock and wait if still in_progress.
        SELECT *
        INTO v_rec
        FROM public.idempotency_records ir
        WHERE ir.player_id = p_player_id
          AND ir.operation = p_operation
          AND ir.idempotency_key = p_idempotency_key
        FOR UPDATE;

        -- If the concurrent claimer rolled back, no row is visible; retry the claim loop.
        IF NOT FOUND THEN
            CONTINUE;
        END IF;

        IF v_rec.request_hash IS DISTINCT FROM p_request_hash THEN
            RETURN QUERY SELECT 'REUSED'::text, v_rec.idempotency_record_id, 409, NULL::jsonb, v_rec.resource_id;
            RETURN;
        END IF;

        IF v_rec.status = 'expired' OR clock_timestamp() >= v_rec.expires_at THEN
            RETURN QUERY SELECT 'EXPIRED'::text, v_rec.idempotency_record_id, 409, NULL::jsonb, v_rec.resource_id;
            RETURN;
        END IF;

        RETURN QUERY SELECT
            'REPLAY'::text,
            v_rec.idempotency_record_id,
            v_rec.response_status,
            v_rec.response_snapshot,
            v_rec.resource_id;
        RETURN;
    END LOOP;
END;
$$;

CREATE OR REPLACE FUNCTION public.complete_idempotency_key(
    p_record_id uuid,
    p_response_status integer,
    p_response_snapshot jsonb,
    p_resource_id uuid DEFAULT NULL
)
RETURNS void
LANGUAGE plpgsql
AS $$
BEGIN
    UPDATE public.idempotency_records
    SET status = 'completed',
        response_status = p_response_status,
        response_snapshot = p_response_snapshot,
        resource_id = p_resource_id
    WHERE idempotency_record_id = p_record_id
      AND status = 'in_progress';

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Cannot complete idempotency_record_id % (not found or not in_progress)', p_record_id
            USING ERRCODE = 'check_violation';
    END IF;
END;
$$;

CREATE OR REPLACE FUNCTION public.prune_expired_idempotency_snapshots(
    p_batch_size integer DEFAULT 500
)
RETURNS integer
LANGUAGE plpgsql
AS $$
DECLARE
    v_pruned integer;
BEGIN
    WITH expired_batch AS (
        SELECT ir.idempotency_record_id
        FROM public.idempotency_records ir
        WHERE ir.status = 'completed'
          AND ir.expires_at <= clock_timestamp()
        ORDER BY ir.expires_at ASC
        LIMIT p_batch_size
        FOR UPDATE SKIP LOCKED
    )
    UPDATE public.idempotency_records ir
    SET status = 'expired',
        response_status = NULL,
        response_snapshot = NULL
    FROM expired_batch eb
    WHERE ir.idempotency_record_id = eb.idempotency_record_id;

    GET DIAGNOSTICS v_pruned = ROW_COUNT;
    RETURN v_pruned;
END;
$$;

-- H. Baseline client-access protection (RLS + privilege revocation; rocket_api policies added in 0005)
ALTER TABLE public.game_sessions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.question_reservations ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.session_questions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.submissions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.idempotency_records ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON public.game_sessions FROM anon, authenticated;
REVOKE ALL ON public.question_reservations FROM anon, authenticated;
REVOKE ALL ON public.session_questions FROM anon, authenticated;
REVOKE ALL ON public.submissions FROM anon, authenticated;
REVOKE ALL ON public.idempotency_records FROM anon, authenticated;

REVOKE ALL ON FUNCTION public.claim_idempotency_key(uuid, text, uuid, text, interval) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.complete_idempotency_key(uuid, integer, jsonb, uuid) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.prune_expired_idempotency_snapshots(integer) FROM PUBLIC, anon, authenticated;
