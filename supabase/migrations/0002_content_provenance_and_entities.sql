-- Migration 0002: Content provenance, questions, immutable revisions, entities, aliases, and question answers
-- Follows approved Milestone 1 specification in DATABASE_SCHEMA.md.

-- 1. data_sources
CREATE TABLE public.data_sources (
    source_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name text NOT NULL,
    source_url text NOT NULL,
    dataset_version text NOT NULL,
    license_id text NOT NULL,
    attribution text NOT NULL,
    retrieved_at timestamptz NOT NULL,
    checksum text NULL,
    notes text NULL
);

CREATE INDEX data_sources_name_version_idx
    ON public.data_sources (name, dataset_version);

CREATE INDEX data_sources_license_id_idx
    ON public.data_sources (license_id);

-- 2. questions (current_revision FK added after question_revisions)
CREATE TABLE public.questions (
    question_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    status text NOT NULL DEFAULT 'draft',
    current_revision integer NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT questions_status_chk
        CHECK (status IN ('draft', 'approved', 'retired')),
    CONSTRAINT questions_current_revision_required_chk
        CHECK (status = 'draft' OR current_revision IS NOT NULL)
);

CREATE INDEX questions_status_idx
    ON public.questions (status);

-- 3. question_revisions
CREATE TABLE public.question_revisions (
    question_id uuid NOT NULL,
    revision integer NOT NULL,
    prompt text NOT NULL,
    category text NOT NULL,
    difficulty smallint NOT NULL,
    semantic_fingerprint text NULL,
    locale text NOT NULL,
    content_hash text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    approved_at timestamptz NULL,
    CONSTRAINT question_revisions_pkey
        PRIMARY KEY (question_id, revision),
    CONSTRAINT question_revisions_question_id_fkey
        FOREIGN KEY (question_id)
        REFERENCES public.questions (question_id)
        ON DELETE RESTRICT,
    CONSTRAINT question_revisions_revision_positive_chk
        CHECK (revision > 0)
);

CREATE INDEX question_revisions_locale_category_difficulty_idx
    ON public.question_revisions (locale, category, difficulty);

-- Deferred composite FK ensuring questions.current_revision points to a revision of the same question
ALTER TABLE public.questions
    ADD CONSTRAINT questions_current_revision_fkey
        FOREIGN KEY (question_id, current_revision)
        REFERENCES public.question_revisions (question_id, revision)
        ON DELETE RESTRICT
        DEFERRABLE INITIALLY DEFERRED;

-- 4. entities
CREATE TABLE public.entities (
    entity_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    entity_type text NOT NULL,
    canonical_label text NOT NULL,
    locale text NOT NULL,
    external_ids jsonb NOT NULL DEFAULT '{}'::jsonb,
    status text NOT NULL DEFAULT 'active',
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT entities_status_chk
        CHECK (status IN ('active', 'retired'))
);

CREATE UNIQUE INDEX entities_active_canonical_uidx
    ON public.entities (locale, entity_type, canonical_label)
    WHERE status = 'active';

CREATE INDEX entities_type_status_idx
    ON public.entities (entity_type, status);

CREATE INDEX entities_external_ids_gin_idx
    ON public.entities USING GIN (external_ids);

-- 5. accepted_aliases
CREATE TABLE public.accepted_aliases (
    alias_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    entity_id uuid NOT NULL,
    alias_text text NOT NULL,
    normalized_alias text NOT NULL,
    locale text NOT NULL,
    alias_type text NOT NULL,
    source_id uuid NULL,
    approval_status text NOT NULL DEFAULT 'pending',
    approved_by uuid NULL,
    approved_at timestamptz NULL,
    CONSTRAINT accepted_aliases_entity_id_fkey
        FOREIGN KEY (entity_id)
        REFERENCES public.entities (entity_id)
        ON DELETE RESTRICT,
    CONSTRAINT accepted_aliases_source_id_fkey
        FOREIGN KEY (source_id)
        REFERENCES public.data_sources (source_id)
        ON DELETE RESTRICT,
    CONSTRAINT accepted_aliases_entity_locale_norm_key
        UNIQUE (entity_id, locale, normalized_alias),
    CONSTRAINT accepted_aliases_approval_status_chk
        CHECK (approval_status IN ('pending', 'approved', 'retired'))
);

CREATE INDEX accepted_aliases_locale_normalized_idx
    ON public.accepted_aliases (locale, normalized_alias);

CREATE INDEX accepted_aliases_entity_id_idx
    ON public.accepted_aliases (entity_id);

CREATE INDEX accepted_aliases_approval_status_idx
    ON public.accepted_aliases (approval_status);

-- 6. question_answers
CREATE TABLE public.question_answers (
    mapping_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    question_id uuid NOT NULL,
    question_revision integer NOT NULL,
    entity_id uuid NOT NULL,
    evidence text NOT NULL,
    approval_status text NOT NULL DEFAULT 'pending',
    approved_by uuid NULL,
    approved_at timestamptz NULL,
    CONSTRAINT question_answers_question_revision_fkey
        FOREIGN KEY (question_id, question_revision)
        REFERENCES public.question_revisions (question_id, revision)
        ON DELETE RESTRICT,
    CONSTRAINT question_answers_entity_id_fkey
        FOREIGN KEY (entity_id)
        REFERENCES public.entities (entity_id)
        ON DELETE RESTRICT,
    CONSTRAINT question_answers_question_rev_entity_key
        UNIQUE (question_id, question_revision, entity_id),
    CONSTRAINT question_answers_approval_status_chk
        CHECK (approval_status IN ('pending', 'approved', 'retired'))
);

CREATE INDEX question_answers_q_rev_approval_idx
    ON public.question_answers (question_id, question_revision, approval_status);

CREATE INDEX question_answers_entity_id_idx
    ON public.question_answers (entity_id);

-- 7. Baseline client-access protection (RLS + privilege revocation; rocket_api policies added in 0005)
ALTER TABLE public.data_sources ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.questions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.question_revisions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.entities ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.accepted_aliases ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.question_answers ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON public.data_sources FROM anon, authenticated;
REVOKE ALL ON public.questions FROM anon, authenticated;
REVOKE ALL ON public.question_revisions FROM anon, authenticated;
REVOKE ALL ON public.entities FROM anon, authenticated;
REVOKE ALL ON public.accepted_aliases FROM anon, authenticated;
REVOKE ALL ON public.question_answers FROM anon, authenticated;
