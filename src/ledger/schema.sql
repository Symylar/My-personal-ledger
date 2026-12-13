-- Ledger schema. Every statement is idempotent (IF NOT EXISTS).

CREATE TABLE IF NOT EXISTS accounts (
    id          INTEGER PRIMARY KEY,
    name        TEXT    NOT NULL UNIQUE COLLATE NOCASE  -- unique ignoring case
                CHECK (length(trim(name)) > 0),
    type        TEXT    NOT NULL
                CHECK (type IN ('asset','liability','equity','income','expense')),
    created_at  TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS journal_entries (
    id                 INTEGER PRIMARY KEY,
    entry_date         TEXT    NOT NULL CHECK (date(entry_date) IS entry_date), -- strict YYYY-MM-DD
    description        TEXT    NOT NULL CHECK (length(trim(description)) > 0),
    status             TEXT    NOT NULL DEFAULT 'draft'
                       CHECK (status IN ('draft','posted')),
    posted_at          TEXT,
    reverses_entry_id  INTEGER UNIQUE REFERENCES journal_entries(id),
    CHECK ((status = 'posted') = (posted_at IS NOT NULL))
);

CREATE TABLE IF NOT EXISTS journal_lines (
    id          INTEGER PRIMARY KEY,
    entry_id    INTEGER NOT NULL REFERENCES journal_entries(id) ON DELETE CASCADE,
    account_id  INTEGER NOT NULL REFERENCES accounts(id) ON DELETE RESTRICT,
    debit       INTEGER NOT NULL DEFAULT 0 CHECK (typeof(debit)  = 'integer' AND debit  >= 0),
    credit      INTEGER NOT NULL DEFAULT 0 CHECK (typeof(credit) = 'integer' AND credit >= 0),
    CHECK ((debit > 0 AND credit = 0) OR (debit = 0 AND credit > 0))   -- exactly one side
);

CREATE INDEX IF NOT EXISTS ix_lines_entry   ON journal_lines(entry_id);
CREATE INDEX IF NOT EXISTS ix_lines_account ON journal_lines(account_id);
