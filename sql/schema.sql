-- documents: WHAT the instrument is. One row per circular / Master Direction.
CREATE TABLE IF NOT EXISTS documents (
    id               BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    identity_key     TEXT        NOT NULL UNIQUE,
    issuer           TEXT        NOT NULL,
    reference_no     TEXT,
    series_no        TEXT,
    title            TEXT        NOT NULL,
    issue_date       DATE        NOT NULL,
    source_url       TEXT        NOT NULL,
    first_seen_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_checked_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- document_versions: WHAT IT SAID. One row per distinct text of a document.
CREATE TABLE IF NOT EXISTS document_versions (
    id                 BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    document_id        BIGINT      NOT NULL REFERENCES documents (id) ON DELETE RESTRICT,
    version_number     INTEGER     NOT NULL CHECK (version_number >= 1),
    content_hash       TEXT        NOT NULL,
    extracted_text     TEXT        NOT NULL,
    source_updated_on  DATE,
    fetched_at         TIMESTAMPTZ NOT NULL,
    search_vector      TSVECTOR GENERATED ALWAYS AS
                           (to_tsvector('english', extracted_text)) STORED,
    UNIQUE (document_id, version_number),
    UNIQUE (document_id, content_hash)
);

-- Date filter
CREATE INDEX IF NOT EXISTS idx_documents_issue_date ON documents (issue_date);

-- Keyword search
CREATE INDEX IF NOT EXISTS idx_versions_search ON document_versions USING GIN (search_vector);
