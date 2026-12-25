-- Local read-through cache of upstream kurso documents for outage resilience.
-- SAGE remains downstream: this is a cache, not an ingest/corpus owner.

CREATE TABLE IF NOT EXISTS upstream_documents (
    id            text PRIMARY KEY,
    cmo_reference text NOT NULL,
    title         text NOT NULL,
    year          integer,
    category      text,
    source_url    text,
    document_url  text,
    markdown      text,
    fetched_at    timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS upstream_documents_category_idx
    ON upstream_documents (category);
CREATE INDEX IF NOT EXISTS upstream_documents_cmo_ref_idx
    ON upstream_documents (lower(cmo_reference));
