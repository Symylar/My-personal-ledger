-- Ledger schema. Every statement is idempotent (IF NOT EXISTS).

CREATE TABLE IF NOT EXISTS accounts (
    id          INTEGER PRIMARY KEY,
    name        TEXT    NOT NULL UNIQUE COLLATE NOCASE  -- unique ignoring case
                CHECK (length(trim(name)) > 0),
    type        TEXT    NOT NULL
                CHECK (type IN ('asset','liability','equity','income','expense')),
    created_at  TEXT    NOT NULL DEFAULT (datetime('now'))
);
