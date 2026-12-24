-- Phase 1: research runs. Additive only. Runs keep their own tables; nothing here is read by existing statistics.

CREATE TABLE runs (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id       INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    objective        TEXT NOT NULL,
    config_json      TEXT NOT NULL,                 -- everything that shapes the run, prompt version included
    status           TEXT NOT NULL DEFAULT 'queued' CHECK (status IN
                     ('queued', 'running', 'waiting_quota', 'waiting_login', 'blocked', 'interrupted', 'cancelled', 'completed', 'failed')),
    status_reason    TEXT,
    budget_usd       REAL NOT NULL,                 -- list-price equivalent, not a bill
    cancel_requested INTEGER NOT NULL DEFAULT 0,
    report_path      TEXT,
    created_at       INTEGER NOT NULL,
    started_at       INTEGER,
    finished_at      INTEGER
);
CREATE INDEX idx_runs_project ON runs(project_id, id);

-- One row per unit of work. Its result and the rows derived from it are committed together.
CREATE TABLE work_items (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id      INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    stage       TEXT NOT NULL,
    item_key    TEXT NOT NULL,
    input_hash  TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'running', 'done', 'skipped', 'dead')),
    attempts    INTEGER NOT NULL DEFAULT 0,
    not_before  INTEGER NOT NULL DEFAULT 0,
    output_json TEXT,
    error_class TEXT,
    error_text  TEXT,
    created_at  INTEGER NOT NULL,
    finished_at INTEGER,
    UNIQUE (run_id, stage, item_key)
);
CREATE INDEX idx_work_items_next ON work_items(run_id, stage, status);
CREATE INDEX idx_work_items_hash ON work_items(stage, input_hash, status);

-- Budget ledger and call log. 'reserved' rows hold the worst possible cost until the call is reconciled.
CREATE TABLE llm_calls (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id          INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    work_item_id    INTEGER REFERENCES work_items(id) ON DELETE SET NULL,
    stage           TEXT NOT NULL,
    provider        TEXT NOT NULL,
    model           TEXT NOT NULL,
    effort          TEXT,
    prompt_version  TEXT NOT NULL,
    state           TEXT NOT NULL DEFAULT 'reserved' CHECK (state IN ('reserved', 'settled')),
    outcome         TEXT,                           -- provider status, or 'lost' if the process died during the call
    reserved_usd    REAL NOT NULL,
    cost_usd        REAL,                           -- list-price equivalent
    cost_known      INTEGER,
    tokens_in       INTEGER, tokens_cache_write INTEGER, tokens_cache_read INTEGER, tokens_out INTEGER, web_searches INTEGER,
    duration_s      REAL,
    quota_json      TEXT,                           -- share of the subscription windows in use, as reported with the call
    error_text      TEXT,
    started_at      INTEGER NOT NULL,
    finished_at     INTEGER
);
CREATE INDEX idx_llm_calls_run ON llm_calls(run_id, stage, state);

CREATE TABLE signals (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id           INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    project_id       INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    post_id          TEXT NOT NULL,
    item_kind        TEXT NOT NULL CHECK (item_kind IN ('post', 'comment')),
    item_id          TEXT NOT NULL,
    author_key       TEXT,                          -- hash, only for counting; NULL if the author is unknown
    community        TEXT NOT NULL,
    said_at          INTEGER,
    stance           TEXT NOT NULL CHECK (stance IN ('supports', 'against')),
    role             TEXT NOT NULL,                 -- first_hand, observer or seller
    certainty        TEXT NOT NULL,
    actor            TEXT NOT NULL,
    job              TEXT NOT NULL,
    obstacle         TEXT NOT NULL,
    workaround       TEXT,
    tools_json       TEXT NOT NULL DEFAULT '[]',
    payment          TEXT NOT NULL,                 -- paying, would_pay, price_complaint or none
    quote            TEXT NOT NULL,                 -- found verbatim in the stored item
    created_at       INTEGER NOT NULL,
    UNIQUE (run_id, item_kind, item_id, quote)
);
CREATE INDEX idx_signals_run ON signals(run_id);

CREATE TABLE opportunities (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id        INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    project_id    INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    cluster_key   TEXT NOT NULL,
    title         TEXT NOT NULL,
    problem       TEXT NOT NULL,
    customer      TEXT NOT NULL,
    evidence_json TEXT NOT NULL DEFAULT '{}',       -- counts computed by code
    outcome       TEXT CHECK (outcome IN ('REJECT', 'RESEARCH FURTHER', 'SHORTLIST')),   -- NULL: not investigated
    outcome_json  TEXT,                             -- reasons, what is missing, rank
    created_at    INTEGER NOT NULL,
    UNIQUE (run_id, cluster_key)
);
CREATE TABLE opportunity_signals (
    opportunity_id INTEGER NOT NULL REFERENCES opportunities(id) ON DELETE CASCADE,
    signal_id      INTEGER NOT NULL REFERENCES signals(id) ON DELETE CASCADE,
    kept           INTEGER NOT NULL DEFAULT 1,      -- 0: removed by the verify stage
    PRIMARY KEY (opportunity_id, signal_id)
);

-- Every statement in a report belongs to exactly one class.
CREATE TABLE opportunity_statements (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    opportunity_id INTEGER NOT NULL REFERENCES opportunities(id) ON DELETE CASCADE,
    ref            TEXT NOT NULL,                   -- S1, E1, I1, A1: cited by other statements
    class          TEXT NOT NULL CHECK (class IN ('source', 'external', 'inference', 'assumption')),
    topic          TEXT,
    text           TEXT NOT NULL,
    url            TEXT,                            -- external only
    excerpt        TEXT,
    signal_id      INTEGER REFERENCES signals(id) ON DELETE CASCADE,   -- source only
    refs_json      TEXT NOT NULL DEFAULT '[]',      -- what an inference rests on
    created_at     INTEGER NOT NULL,
    UNIQUE (opportunity_id, ref)
);

-- Next free request slot per archive, shared by every process that uses this database.
CREATE TABLE source_pacer (
    source       TEXT PRIMARY KEY,
    next_slot_at REAL NOT NULL
);
