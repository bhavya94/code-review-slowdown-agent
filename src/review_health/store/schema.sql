-- No table holds a title, a description, comment text or a file path.
-- Times are UTC text, 'YYYY-MM-DDTHH:MM:SSZ', so text order is time order. Flags are 0 or 1.

CREATE TABLE IF NOT EXISTS pull_requests (
    repo                 TEXT    NOT NULL,
    number               INTEGER NOT NULL,
    author_login         TEXT,
    author_is_person     INTEGER NOT NULL CHECK (author_is_person IN (0, 1)),
    is_draft             INTEGER NOT NULL CHECK (is_draft IN (0, 1)),
    state                TEXT    NOT NULL,
    created_at           TEXT    NOT NULL,
    opened_for_review_at TEXT,
    merged_at            TEXT,
    closed_at            TEXT,
    updated_at           TEXT    NOT NULL,
    additions            INTEGER NOT NULL,
    deletions            INTEGER NOT NULL,
    changed_files        INTEGER NOT NULL,
    docs_only            INTEGER NOT NULL CHECK (docs_only IN (0, 1)),
    touches_tests        INTEGER NOT NULL CHECK (touches_tests IN (0, 1)),
    PRIMARY KEY (repo, number)
) STRICT;

CREATE TABLE IF NOT EXISTS reviews (
    repo               TEXT    NOT NULL,
    review_id          TEXT    NOT NULL PRIMARY KEY,
    pr_number          INTEGER NOT NULL,
    reviewer_login     TEXT,
    reviewer_is_person INTEGER NOT NULL CHECK (reviewer_is_person IN (0, 1)),
    state              TEXT    NOT NULL,
    submitted_at       TEXT    NOT NULL,
    FOREIGN KEY (repo, pr_number) REFERENCES pull_requests (repo, number) ON DELETE CASCADE
) STRICT;

CREATE TABLE IF NOT EXISTS issues (
    repo             TEXT    NOT NULL,
    number           INTEGER NOT NULL,
    author_is_person INTEGER NOT NULL CHECK (author_is_person IN (0, 1)),
    created_at       TEXT    NOT NULL,
    closed_at        TEXT,
    updated_at       TEXT    NOT NULL,
    state_reason     TEXT,
    PRIMARY KEY (repo, number)
) STRICT;

CREATE TABLE IF NOT EXISTS sync_state (
    repo                TEXT NOT NULL PRIMARY KEY,
    status              TEXT NOT NULL,
    started_at          TEXT,
    finished_at         TEXT,
    synced_through      TEXT,
    covered_from        TEXT,
    has_issues          INTEGER CHECK (has_issues IN (0, 1)),
    error_code          TEXT,
    retry_at            TEXT
) STRICT;

CREATE INDEX IF NOT EXISTS pull_requests_created ON pull_requests (repo, created_at);
CREATE INDEX IF NOT EXISTS pull_requests_closed ON pull_requests (repo, closed_at);
CREATE INDEX IF NOT EXISTS reviews_submitted ON reviews (repo, submitted_at);
CREATE INDEX IF NOT EXISTS reviews_pull_request ON reviews (repo, pr_number);
CREATE INDEX IF NOT EXISTS issues_created ON issues (repo, created_at);
CREATE INDEX IF NOT EXISTS issues_closed ON issues (repo, closed_at);

-- An investigation is unique on what decides its answer: the data (synced_through), the model and the prompt.
-- model is 'none' when no model key is set. report is the saved report as JSON.
CREATE TABLE IF NOT EXISTS investigations (
    id             TEXT NOT NULL PRIMARY KEY,
    repo           TEXT NOT NULL,
    period         TEXT NOT NULL,
    synced_through TEXT NOT NULL,
    model          TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    status         TEXT NOT NULL,
    started_at     TEXT NOT NULL,
    finished_at    TEXT,
    cost_usd       REAL NOT NULL,
    report         TEXT,
    UNIQUE (repo, period, synced_through, model, prompt_version)
) STRICT;

-- One row per model turn or tool call. input and fact_ids are JSON.
CREATE TABLE IF NOT EXISTS steps (
    investigation_id   TEXT    NOT NULL REFERENCES investigations (id) ON DELETE CASCADE,
    number             INTEGER NOT NULL,
    kind               TEXT    NOT NULL,
    seconds            REAL    NOT NULL,
    tool               TEXT,
    input              TEXT,
    fact_ids           TEXT    NOT NULL,
    input_tokens       INTEGER NOT NULL,
    output_tokens      INTEGER NOT NULL,
    cache_read_tokens  INTEGER NOT NULL,
    cache_write_tokens INTEGER NOT NULL,
    error              TEXT,
    PRIMARY KEY (investigation_id, number)
) STRICT;

-- What the model wrote or saw in each step, as JSON: a model turn's text and tool calls, or what a tool call sent
-- back to the model. A table of its own, so a store made before it gains it and the steps stay as they were.
CREATE TABLE IF NOT EXISTS transcript (
    investigation_id TEXT    NOT NULL REFERENCES investigations (id) ON DELETE CASCADE,
    number           INTEGER NOT NULL,
    content          TEXT    NOT NULL,
    PRIMARY KEY (investigation_id, number)
) STRICT;
