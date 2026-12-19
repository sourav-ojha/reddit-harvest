-- Phase 3.5: classification, work-request queue, sync watches, ideas.

CREATE TABLE taxonomies (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    version     INTEGER NOT NULL,
    rubric_md   TEXT NOT NULL,
    schema_json TEXT NOT NULL,         -- {"fields": {...}, "positive_field": "...", "required_if_positive": [...]}
    created_at  INTEGER NOT NULL,
    UNIQUE (name, version)
);

CREATE TABLE classifications (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    item_kind     TEXT NOT NULL CHECK (item_kind IN ('post', 'comment')),
    item_id       TEXT NOT NULL,
    taxonomy_id   INTEGER NOT NULL REFERENCES taxonomies(id),
    labels_json   TEXT NOT NULL,
    is_positive   INTEGER,             -- copy of the taxonomy's positive_field, for cheap filtering
    score         REAL,                -- 0-100
    rationale     TEXT,
    classified_by TEXT,
    classified_at INTEGER NOT NULL,
    review_status TEXT NOT NULL DEFAULT 'auto' CHECK (review_status IN ('auto', 'confirmed', 'rejected', 'overridden')),
    review_note   TEXT,
    UNIQUE (item_kind, item_id, taxonomy_id)
);
CREATE INDEX idx_class_tax_pos ON classifications(taxonomy_id, is_positive, score);

-- Work queue shared by dashboard, Claude and the worker
CREATE TABLE requests (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    kind         TEXT NOT NULL,        -- classify | sync | fetch_comments | other
    payload_json TEXT NOT NULL DEFAULT '{}',
    status       TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'in_progress', 'done', 'failed', 'cancelled')),
    created_by   TEXT,
    created_at   INTEGER NOT NULL,
    claimed_at   INTEGER,
    completed_at INTEGER,
    result_json  TEXT
);
CREATE INDEX idx_requests_status ON requests(status, kind);

-- A watch = standing instruction to keep a subreddit (optionally filtered) synced locally
CREATE TABLE watches (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    name           TEXT NOT NULL UNIQUE,
    subreddit      TEXT,
    query          TEXT,
    author         TEXT,
    backfill_after INTEGER NOT NULL,   -- epoch: how far back to keep
    schedule_s     INTEGER NOT NULL DEFAULT 86400,
    max_age_s      INTEGER NOT NULL DEFAULT 21600,
    enabled        INTEGER NOT NULL DEFAULT 1,
    created_at     INTEGER NOT NULL,
    last_run_at    INTEGER,
    next_run_at    INTEGER,
    last_status    TEXT,
    last_error     TEXT,
    new_items_total INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE sync_runs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    watch_id    INTEGER NOT NULL REFERENCES watches(id) ON DELETE CASCADE,
    started_at  INTEGER NOT NULL,
    finished_at INTEGER,
    status      TEXT,
    new_posts   INTEGER,
    requests    INTEGER,
    sources     TEXT,
    error       TEXT
);

-- Ideas layer (first use case: product ideas / user pain points)
CREATE TABLE ideas (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    title               TEXT NOT NULL,
    problem_statement   TEXT,
    personas            TEXT,
    domain              TEXT,
    status              TEXT NOT NULL DEFAULT 'new' CHECK (status IN ('new', 'validating', 'building', 'shipped', 'dropped')),
    maintenance_profile TEXT CHECK (maintenance_profile IN ('A', 'B', 'C', 'D')),
    revenue_model       TEXT,
    build_effort        TEXT,
    demand_score        REAL,
    feasibility_score   REAL,
    total_score         REAL,
    notes_md            TEXT,
    project             TEXT,
    created_at          INTEGER NOT NULL,
    updated_at          INTEGER NOT NULL
);

CREATE TABLE idea_evidence (
    idea_id   INTEGER NOT NULL REFERENCES ideas(id) ON DELETE CASCADE,
    kind      TEXT NOT NULL CHECK (kind IN ('post', 'comment')),
    ref_id    TEXT NOT NULL,
    quote     TEXT,
    created_at INTEGER NOT NULL,
    PRIMARY KEY (idea_id, kind, ref_id)
);
