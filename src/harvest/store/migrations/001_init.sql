-- Core store. Portable-ish SQL: FTS5 is the only SQLite-specific part (see store/fts.py).

CREATE TABLE subreddits (
    name_lc            TEXT PRIMARY KEY,
    id                 TEXT,
    name               TEXT,
    title              TEXT,
    public_description TEXT,
    subscribers        INTEGER,
    created_utc        INTEGER,
    over18             INTEGER,
    rules_json         TEXT,
    raw_json           TEXT,
    source             TEXT,
    fetched_at         INTEGER
);

CREATE TABLE posts (
    id                  TEXT PRIMARY KEY,
    subreddit           TEXT,
    subreddit_lc        TEXT,
    author              TEXT,
    title               TEXT,
    selftext            TEXT,
    url                 TEXT,
    permalink           TEXT,
    domain              TEXT,
    score               INTEGER,
    num_comments        INTEGER,
    upvote_ratio        REAL,
    created_utc         INTEGER,
    link_flair_text     TEXT,
    over_18             INTEGER,
    is_self             INTEGER,
    is_removed          INTEGER NOT NULL DEFAULT 0,
    raw_json            TEXT,
    source              TEXT,
    fetched_at          INTEGER,
    comments_fetched_at INTEGER,
    comments_stored     INTEGER
);
CREATE INDEX idx_posts_sub_time ON posts(subreddit_lc, created_utc);
CREATE INDEX idx_posts_author ON posts(author);
CREATE INDEX idx_posts_time ON posts(created_utc);

CREATE TABLE comments (
    id          TEXT PRIMARY KEY,
    post_id     TEXT NOT NULL,
    parent_id   TEXT,
    author      TEXT,
    body        TEXT,
    score       INTEGER,
    created_utc INTEGER,
    depth       INTEGER,
    is_removed  INTEGER NOT NULL DEFAULT 0,
    raw_json    TEXT,
    source      TEXT,
    fetched_at  INTEGER
);
CREATE INDEX idx_comments_post ON comments(post_id, created_utc);
CREATE INDEX idx_comments_author ON comments(author);

-- Full-text search (external-content tables kept in sync by triggers)
CREATE VIRTUAL TABLE posts_fts USING fts5(title, selftext, content='posts', content_rowid='rowid');
CREATE TRIGGER posts_ai AFTER INSERT ON posts BEGIN
    INSERT INTO posts_fts(rowid, title, selftext) VALUES (new.rowid, new.title, new.selftext);
END;
CREATE TRIGGER posts_ad AFTER DELETE ON posts BEGIN
    INSERT INTO posts_fts(posts_fts, rowid, title, selftext) VALUES ('delete', old.rowid, old.title, old.selftext);
END;
CREATE TRIGGER posts_au AFTER UPDATE ON posts BEGIN
    INSERT INTO posts_fts(posts_fts, rowid, title, selftext) VALUES ('delete', old.rowid, old.title, old.selftext);
    INSERT INTO posts_fts(rowid, title, selftext) VALUES (new.rowid, new.title, new.selftext);
END;

CREATE VIRTUAL TABLE comments_fts USING fts5(body, content='comments', content_rowid='rowid');
CREATE TRIGGER comments_ai AFTER INSERT ON comments BEGIN
    INSERT INTO comments_fts(rowid, body) VALUES (new.rowid, new.body);
END;
CREATE TRIGGER comments_ad AFTER DELETE ON comments BEGIN
    INSERT INTO comments_fts(comments_fts, rowid, body) VALUES ('delete', old.rowid, old.body);
END;
CREATE TRIGGER comments_au AFTER UPDATE ON comments BEGIN
    INSERT INTO comments_fts(comments_fts, rowid, body) VALUES ('delete', old.rowid, old.body);
    INSERT INTO comments_fts(rowid, body) VALUES (new.rowid, new.body);
END;

-- Which (scope, time window) ranges have been fetched from a source: drives local-first logic.
CREATE TABLE coverage (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    scope       TEXT NOT NULL,       -- e.g. 'posts|sub=sideproject|q='
    after_utc   INTEGER NOT NULL,
    before_utc  INTEGER NOT NULL,
    fetched_at  INTEGER NOT NULL,
    source      TEXT,
    item_count  INTEGER
);
CREATE INDEX idx_coverage_scope ON coverage(scope, after_utc);

-- Ops
CREATE TABLE fetch_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ts          INTEGER NOT NULL,
    source      TEXT NOT NULL,
    kind        TEXT NOT NULL,
    status      TEXT NOT NULL,
    latency_ms  INTEGER,
    items       INTEGER,
    message     TEXT,
    params_json TEXT
);
CREATE INDEX idx_fetch_log_ts ON fetch_log(ts);

CREATE TABLE source_health (
    key         TEXT PRIMARY KEY,    -- '<source>' or '<source>:<kind>'
    state       TEXT NOT NULL DEFAULT 'closed',
    failures    INTEGER NOT NULL DEFAULT 0,
    cooldown_s  INTEGER,
    opened_at   REAL,
    last_error  TEXT,
    last_ok_at  REAL,
    updated_at  REAL
);

-- Research layer (written by Claude / the owner)
CREATE TABLE projects (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL UNIQUE,
    question   TEXT,
    created_at INTEGER NOT NULL
);

CREATE TABLE project_items (
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    kind       TEXT NOT NULL CHECK (kind IN ('post', 'comment', 'subreddit')),
    ref_id     TEXT NOT NULL,
    relevance  INTEGER,
    tags       TEXT,
    note       TEXT,
    added_by   TEXT,
    created_at INTEGER NOT NULL,
    PRIMARY KEY (project_id, kind, ref_id)
);

CREATE TABLE notes (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER REFERENCES projects(id) ON DELETE CASCADE,
    title      TEXT,
    body_md    TEXT NOT NULL,
    created_at INTEGER NOT NULL
);
