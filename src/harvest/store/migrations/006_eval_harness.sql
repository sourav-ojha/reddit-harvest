-- Research Quality v1, Phase 1 (C1): isolated evaluation harness.
-- Everything here is additive and prefixed eval_. Nothing in these tables is read by project statistics, digests,
-- reports, findings or the dashboard's project views, and the eval code never writes to any non-eval_ table
-- (enforced by a SQLite authorizer in the tests).

CREATE TABLE IF NOT EXISTS eval_sets (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL UNIQUE,
    project_id  INTEGER,                         -- informational only, no foreign key
    taxonomy_id INTEGER NOT NULL REFERENCES taxonomies(id),  -- schema the REFERENCE labels follow
    seed        INTEGER NOT NULL,
    spec_json   TEXT NOT NULL,                   -- selection spec, targets, achieved distributions, rationale
    created_at  INTEGER NOT NULL,
    locked_at   INTEGER                          -- reference frozen; holdout scoring allowed only after this
);

-- Frozen copy of each post (and its stored comments) as it was when the set was built.
CREATE TABLE IF NOT EXISTS eval_items (
    set_id           INTEGER NOT NULL REFERENCES eval_sets(id) ON DELETE CASCADE,
    post_id          TEXT NOT NULL,
    split            TEXT NOT NULL CHECK (split IN ('dev', 'test')),
    stratum_json     TEXT NOT NULL,
    selection_reason TEXT NOT NULL,
    content_hash     TEXT NOT NULL,              -- sha256 of title + body at build time
    snapshot_json    TEXT NOT NULL,
    PRIMARY KEY (set_id, post_id)
);
CREATE INDEX IF NOT EXISTS idx_eval_items_split ON eval_items(set_id, split);

-- A run is one labeller pass over the set.
--   baseline  = existing production predictions, imported (never ground truth)
--   reviewer  = independent blind relabel used to FORM the reference
--   candidate = a pipeline version under test, scored against the reference
CREATE TABLE IF NOT EXISTS eval_runs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    set_id      INTEGER NOT NULL REFERENCES eval_sets(id) ON DELETE CASCADE,
    kind        TEXT NOT NULL CHECK (kind IN ('baseline', 'reviewer', 'candidate')),
    label       TEXT NOT NULL,
    taxonomy_id INTEGER NOT NULL REFERENCES taxonomies(id),
    profile     TEXT NOT NULL DEFAULT 'full',    -- context profile the labeller is shown
    config_json TEXT NOT NULL DEFAULT '{}',
    created_at  INTEGER NOT NULL,
    created_by  TEXT,
    UNIQUE (set_id, label)
);

CREATE TABLE IF NOT EXISTS eval_labels (
    run_id       INTEGER NOT NULL REFERENCES eval_runs(id) ON DELETE CASCADE,
    post_id      TEXT NOT NULL,
    labels_json  TEXT NOT NULL,
    is_positive  INTEGER,
    rationale    TEXT,
    context_json TEXT NOT NULL,                  -- exact context shown (profile, chars sent, hash) or recorded:false
    created_at   INTEGER NOT NULL,
    PRIMARY KEY (run_id, post_id)
);

-- The reference. A row is either model consensus (basis 'model_consensus', provisional) or human-adjudicated
-- (basis 'human', ground truth). Disagreements are never resolved silently: they stay 'pending' until a human acts.
CREATE TABLE IF NOT EXISTS eval_reference (
    set_id           INTEGER NOT NULL REFERENCES eval_sets(id) ON DELETE CASCADE,
    post_id          TEXT NOT NULL,
    status           TEXT NOT NULL CHECK (status IN ('incomplete', 'pending', 'agreed', 'tools_only', 'adjudicated', 'excluded')),
    audit_selected   INTEGER NOT NULL DEFAULT 0, -- agreed item picked for the human random check
    labels_json      TEXT,
    is_positive      INTEGER,
    basis            TEXT CHECK (basis IN ('model_consensus', 'human')),
    disagreements_json TEXT,
    off_topic        INTEGER,
    reviewer_note    TEXT,
    adjudicated_by   TEXT,
    adjudicated_at   INTEGER,
    updated_at       INTEGER NOT NULL,
    PRIMARY KEY (set_id, post_id)
);

-- Who looked at or scored the locked holdout, and when.
CREATE TABLE IF NOT EXISTS eval_holdout_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    set_id     INTEGER NOT NULL REFERENCES eval_sets(id) ON DELETE CASCADE,
    run_label  TEXT,
    action     TEXT NOT NULL,                    -- score | label | adjudicate_view | adjudicate
    note       TEXT,
    created_at INTEGER NOT NULL
);
