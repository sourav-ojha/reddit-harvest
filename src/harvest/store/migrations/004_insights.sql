-- Phase D (v2): entities (tools, competitors, prices, personas, terms people mention) and their mentions.
CREATE TABLE entities (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    kind       TEXT NOT NULL CHECK (kind IN ('tool', 'competitor', 'price', 'persona', 'term')),
    name       TEXT NOT NULL,
    note       TEXT,
    created_at INTEGER NOT NULL,
    UNIQUE (project_id, kind, name)
);
CREATE TABLE entity_mentions (
    entity_id  INTEGER NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
    item_kind  TEXT NOT NULL CHECK (item_kind IN ('post', 'comment')),
    item_id    TEXT NOT NULL,
    sentiment  TEXT CHECK (sentiment IN ('positive', 'negative', 'neutral')),
    quote      TEXT,
    quote_verified INTEGER,
    created_at INTEGER NOT NULL,
    PRIMARY KEY (entity_id, item_kind, item_id)
);
CREATE INDEX idx_entity_mentions_item ON entity_mentions(item_kind, item_id);
