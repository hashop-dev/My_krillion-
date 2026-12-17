-- Migration 0003: Score versions, rarity scores, daily puzzles, and puzzle questions
-- Follows approved Milestone 1 specification in DATABASE_SCHEMA.md.
-- Note: Immutability triggers and backend rocket_api RLS policies belong in Migration 0005.

-- A. score_versions
CREATE TABLE public.score_versions (
    score_version_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    mode text NOT NULL,
    version_number integer NOT NULL,
    status text NOT NULL DEFAULT 'draft',
    tier_config jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    published_at timestamptz NULL,
    CONSTRAINT score_versions_mode_chk
        CHECK (mode IN ('unlimited', 'daily')),
    CONSTRAINT score_versions_version_number_positive_chk
        CHECK (version_number > 0),
    CONSTRAINT score_versions_status_chk
        CHECK (status IN ('draft', 'active', 'frozen', 'retired')),
    CONSTRAINT score_versions_mode_version_key
        UNIQUE (mode, version_number),
    CONSTRAINT score_versions_id_mode_key
        UNIQUE (score_version_id, mode)
);

CREATE INDEX score_versions_mode_status_idx
    ON public.score_versions (mode, status);

-- B. rarity_scores
CREATE TABLE public.rarity_scores (
    rarity_score_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    mapping_id uuid NOT NULL,
    score_version_id uuid NOT NULL,
    tier_code text NOT NULL,
    points integer NOT NULL,
    rationale text NOT NULL,
    source_kind text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT rarity_scores_mapping_id_fkey
        FOREIGN KEY (mapping_id)
        REFERENCES public.question_answers (mapping_id)
        ON DELETE RESTRICT,
    CONSTRAINT rarity_scores_score_version_id_fkey
        FOREIGN KEY (score_version_id)
        REFERENCES public.score_versions (score_version_id)
        ON DELETE RESTRICT,
    CONSTRAINT rarity_scores_mapping_version_key
        UNIQUE (mapping_id, score_version_id),
    CONSTRAINT rarity_scores_points_non_negative_chk
        CHECK (points >= 0),
    CONSTRAINT rarity_scores_source_kind_chk
        CHECK (source_kind IN ('editorial', 'crowd_snapshot'))
);

CREATE INDEX rarity_scores_score_version_mapping_idx
    ON public.rarity_scores (score_version_id, mapping_id);

-- C. daily_puzzles
CREATE TABLE public.daily_puzzles (
    daily_puzzle_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    puzzle_date date NOT NULL,
    mode text NOT NULL DEFAULT 'daily',
    status text NOT NULL DEFAULT 'draft',
    score_version_id uuid NOT NULL,
    rules_version text NOT NULL,
    published_at timestamptz NULL,
    content_hash text NOT NULL,
    CONSTRAINT daily_puzzles_puzzle_date_key
        UNIQUE (puzzle_date),
    CONSTRAINT daily_puzzles_mode_daily_chk
        CHECK (mode = 'daily'),
    CONSTRAINT daily_puzzles_status_chk
        CHECK (status IN ('draft', 'scheduled', 'published', 'retired')),
    CONSTRAINT daily_puzzles_score_version_mode_fkey
        FOREIGN KEY (score_version_id, mode)
        REFERENCES public.score_versions (score_version_id, mode)
        ON DELETE RESTRICT,
    CONSTRAINT daily_puzzles_id_score_version_key
        UNIQUE (daily_puzzle_id, score_version_id)
);

CREATE INDEX daily_puzzles_status_puzzle_date_idx
    ON public.daily_puzzles (status, puzzle_date);

-- D. puzzle_questions
CREATE TABLE public.puzzle_questions (
    daily_puzzle_id uuid NOT NULL,
    position smallint NOT NULL,
    question_id uuid NOT NULL,
    question_revision integer NOT NULL,
    CONSTRAINT puzzle_questions_pkey
        PRIMARY KEY (daily_puzzle_id, position),
    CONSTRAINT puzzle_questions_daily_puzzle_id_fkey
        FOREIGN KEY (daily_puzzle_id)
        REFERENCES public.daily_puzzles (daily_puzzle_id)
        ON DELETE RESTRICT,
    CONSTRAINT puzzle_questions_question_revision_fkey
        FOREIGN KEY (question_id, question_revision)
        REFERENCES public.question_revisions (question_id, revision)
        ON DELETE RESTRICT,
    CONSTRAINT puzzle_questions_puzzle_question_key
        UNIQUE (daily_puzzle_id, question_id),
    CONSTRAINT puzzle_questions_full_pin_key
        UNIQUE (daily_puzzle_id, position, question_id, question_revision),
    CONSTRAINT puzzle_questions_position_range_chk
        CHECK (position BETWEEN 1 AND 7)
);

-- E. Baseline client-access protection (RLS + privilege revocation; rocket_api policies added in 0005)
ALTER TABLE public.score_versions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.rarity_scores ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.daily_puzzles ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.puzzle_questions ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON public.score_versions FROM anon, authenticated;
REVOKE ALL ON public.rarity_scores FROM anon, authenticated;
REVOKE ALL ON public.daily_puzzles FROM anon, authenticated;
REVOKE ALL ON public.puzzle_questions FROM anon, authenticated;
