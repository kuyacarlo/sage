-- SAGE downstream study layer — initial schema
-- SAGE owns only derived study data. CMO documents live upstream in kurso.

CREATE TABLE IF NOT EXISTS courses (
    id                   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    upstream_document_id text,
    cmo_reference        text,
    program_code         text,
    course_code          text NOT NULL DEFAULT '',
    course_title         text NOT NULL,
    units                text,
    classification       text,
    year_level           integer,
    semester             integer,
    competency_tags      text[] NOT NULL DEFAULT '{}',
    source               text NOT NULL DEFAULT 'cmo',
    evidence             text,
    extraction_run_id    uuid,
    created_at           timestamptz NOT NULL DEFAULT now(),
    updated_at           timestamptz NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX IF NOT EXISTS courses_identity_idx
    ON courses (source, coalesce(cmo_reference, ''), coalesce(course_code, ''), lower(course_title));

CREATE INDEX IF NOT EXISTS courses_cmo_reference_idx ON courses (cmo_reference);
CREATE INDEX IF NOT EXISTS courses_program_idx ON courses (program_code);

CREATE TABLE IF NOT EXISTS syllabi (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    course_id       uuid REFERENCES courses(id) ON DELETE SET NULL,
    title           text,
    source_filename text,
    raw_text        text NOT NULL,
    course_code     text,
    course_title    text,
    content_hash    text NOT NULL,
    created_at      timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS syllabi_course_idx ON syllabi (course_id);
CREATE INDEX IF NOT EXISTS syllabi_hash_idx ON syllabi (content_hash);

CREATE TABLE IF NOT EXISTS topics (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    course_id       uuid NOT NULL REFERENCES courses(id) ON DELETE CASCADE,
    syllabus_id     uuid REFERENCES syllabi(id) ON DELETE SET NULL,
    topic_order     integer NOT NULL DEFAULT 0,
    topic_name      text NOT NULL,
    competency      text,
    summary         text NOT NULL DEFAULT '',
    study_prompt    text NOT NULL DEFAULT '',
    source          text NOT NULL DEFAULT 'cmo',
    evidence        text,
    created_at      timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS topics_course_idx ON topics (course_id, topic_order);

CREATE TABLE IF NOT EXISTS study_briefs (
    course_id      uuid PRIMARY KEY REFERENCES courses(id) ON DELETE CASCADE,
    overview       text NOT NULL,
    refs           jsonb NOT NULL DEFAULT '[]'::jsonb,
    starter_prompt text NOT NULL,
    source_hash    text NOT NULL,
    created_at     timestamptz NOT NULL DEFAULT now(),
    updated_at     timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS extraction_runs (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    kind         text NOT NULL,
    input_hash   text NOT NULL,
    extractor    text NOT NULL,
    status       text NOT NULL,
    diagnostics  jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at   timestamptz NOT NULL DEFAULT now()
);
