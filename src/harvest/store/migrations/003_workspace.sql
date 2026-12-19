-- Phase A (v2): project memory. Additive only: nothing existing is dropped or rewritten.
-- A project becomes the unit of memory: goal, sources with roles, tags, findings, actions, versioned summaries, a log.

ALTER TABLE projects ADD COLUMN goal TEXT;
ALTER TABLE projects ADD COLUMN status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'paused', 'done'));
ALTER TABLE projects ADD COLUMN summary_md TEXT;
ALTER TABLE projects ADD COLUMN updated_at INTEGER;
ALTER TABLE projects ADD COLUMN last_reviewed_at INTEGER;
UPDATE projects SET updated_at = created_at WHERE updated_at IS NULL;

ALTER TABLE ideas ADD COLUMN project_id INTEGER REFERENCES projects(id) ON DELETE SET NULL;
UPDATE ideas SET project_id = (SELECT p.id FROM projects p WHERE p.name = ideas.project) WHERE project IS NOT NULL;

-- Where to look: every subreddit a project has considered, with a role and the reason.
-- Rejected sources stay on record so the same dead end is never explored twice.
CREATE TABLE project_subreddits (
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    subreddit  TEXT NOT NULL,                       -- lower-cased
    role       TEXT NOT NULL DEFAULT 'candidate' CHECK (role IN ('core', 'candidate', 'rejected')),
    why        TEXT,
    yield_note TEXT,
    added_by   TEXT,
    added_at   INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    PRIMARY KEY (project_id, subreddit)
);
CREATE INDEX idx_project_subreddits_sub ON project_subreddits(subreddit);

-- Carry over subreddits already attached through project_items (kind = 'subreddit').
INSERT OR IGNORE INTO project_subreddits(project_id, subreddit, role, why, added_by, added_at, updated_at)
SELECT project_id, lower(replace(replace(ref_id, 'r/', ''), '/', '')), 'candidate', note, COALESCE(added_by, 'claude'),
       created_at, created_at
FROM project_items WHERE kind = 'subreddit';

-- Free-form tags on anything (post, comment, idea, finding, subreddit), optionally scoped to a project.
CREATE TABLE tags (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL UNIQUE,                -- normalised: lower-case, [a-z0-9_.:-]
    created_at INTEGER NOT NULL
);
CREATE TABLE item_tags (
    item_kind  TEXT NOT NULL CHECK (item_kind IN ('post', 'comment', 'idea', 'finding', 'subreddit')),
    item_id    TEXT NOT NULL,
    tag_id     INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
    project_id INTEGER NOT NULL DEFAULT 0,          -- 0 = global
    added_by   TEXT,
    created_at INTEGER NOT NULL,
    PRIMARY KEY (item_kind, item_id, tag_id, project_id)
);
CREATE INDEX idx_item_tags_tag ON item_tags(tag_id, item_kind);

-- Claude's per-item takeaway: the "so what", an exact quote, and whether it is worth acting on.
CREATE TABLE item_insights (
    item_kind       TEXT NOT NULL CHECK (item_kind IN ('post', 'comment')),
    item_id         TEXT NOT NULL,
    project_id      INTEGER NOT NULL DEFAULT 0,
    takeaway        TEXT,
    quote           TEXT,
    quote_verified  INTEGER,                        -- 1 if the quote was found verbatim in the stored text
    worth_acting_on INTEGER NOT NULL DEFAULT 0,
    created_by      TEXT,
    created_at      INTEGER NOT NULL,
    PRIMARY KEY (item_kind, item_id, project_id)
);

-- The valuable output of research: a finding is a takeaway with evidence, not a label.
CREATE TABLE findings (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id     INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    type           TEXT NOT NULL DEFAULT 'signal'
                   CHECK (type IN ('signal', 'pain', 'competitor', 'quote', 'trend', 'risk', 'question')),
    title          TEXT NOT NULL,
    body_md        TEXT,
    why_it_matters TEXT,
    confidence     REAL,                            -- 0..1
    status         TEXT NOT NULL DEFAULT 'new' CHECK (status IN ('new', 'confirmed', 'rejected')),
    idea_id        INTEGER REFERENCES ideas(id) ON DELETE SET NULL,
    created_by     TEXT,
    created_at     INTEGER NOT NULL,
    updated_at     INTEGER NOT NULL
);
CREATE INDEX idx_findings_project ON findings(project_id, status);
CREATE TABLE finding_evidence (
    finding_id     INTEGER NOT NULL REFERENCES findings(id) ON DELETE CASCADE,
    kind           TEXT NOT NULL CHECK (kind IN ('post', 'comment')),
    ref_id         TEXT NOT NULL,
    stance         TEXT NOT NULL DEFAULT 'support' CHECK (stance IN ('support', 'counter')),
    quote          TEXT,
    quote_verified INTEGER,
    created_at     INTEGER NOT NULL,
    PRIMARY KEY (finding_id, kind, ref_id)
);

-- Next steps that survive between sessions.
CREATE TABLE action_items (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id         INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    title              TEXT NOT NULL,
    detail             TEXT,
    status             TEXT NOT NULL DEFAULT 'todo' CHECK (status IN ('todo', 'doing', 'done', 'dropped')),
    priority           INTEGER NOT NULL DEFAULT 2 CHECK (priority BETWEEN 1 AND 3),   -- 1 high
    owner              TEXT NOT NULL DEFAULT 'you' CHECK (owner IN ('you', 'claude')),
    due                INTEGER,                     -- epoch (start of due day, UTC)
    related_finding_id INTEGER REFERENCES findings(id) ON DELETE SET NULL,
    related_idea_id    INTEGER REFERENCES ideas(id) ON DELETE SET NULL,
    created_by         TEXT,
    created_at         INTEGER NOT NULL,
    updated_at         INTEGER NOT NULL,
    done_at            INTEGER
);
CREATE INDEX idx_actions_project ON action_items(project_id, status);

-- Versioned summaries: "what changed since last time".
CREATE TABLE project_summaries (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id          INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    version             INTEGER NOT NULL,
    summary_md          TEXT NOT NULL,
    key_findings_json   TEXT,
    open_questions_json TEXT,
    created_by          TEXT,
    created_at          INTEGER NOT NULL,
    UNIQUE (project_id, version)
);

-- Timeline of everything that happens to a project.
CREATE TABLE activity_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    ts         INTEGER NOT NULL,
    actor      TEXT,
    what       TEXT NOT NULL,
    detail     TEXT
);
CREATE INDEX idx_activity_project ON activity_log(project_id, ts);
