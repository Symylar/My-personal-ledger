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

-- Every entry starts life as a draft, so the post guard below always runs.
CREATE TRIGGER IF NOT EXISTS entry_insert_as_draft
BEFORE INSERT ON journal_entries
WHEN NEW.status <> 'draft' OR NEW.posted_at IS NOT NULL
BEGIN
    SELECT RAISE(ABORT, 'entries must be created as drafts');
END;

-- Posting (draft -> posted) needs at least two lines and equal debits and credits.
CREATE TRIGGER IF NOT EXISTS entry_post_guard
BEFORE UPDATE OF status ON journal_entries
WHEN NEW.status = 'posted' AND OLD.status = 'draft'
BEGIN
    SELECT RAISE(ABORT, 'an entry needs at least two lines to be posted')
    WHERE (SELECT COUNT(*) FROM journal_lines WHERE entry_id = NEW.id) < 2;
    SELECT RAISE(ABORT, 'total debits must equal total credits to post')
    WHERE (SELECT COALESCE(SUM(debit), 0) - COALESCE(SUM(credit), 0)
           FROM journal_lines WHERE entry_id = NEW.id) <> 0;
END;

-- Posted entries are frozen: no updates, no deletes, no line changes.
CREATE TRIGGER IF NOT EXISTS entry_no_update_posted
BEFORE UPDATE ON journal_entries
WHEN OLD.status = 'posted'
BEGIN
    SELECT RAISE(ABORT, 'posted entries cannot be changed; reverse them instead');
END;

CREATE TRIGGER IF NOT EXISTS entry_no_delete_posted
BEFORE DELETE ON journal_entries
WHEN OLD.status = 'posted'
BEGIN
    SELECT RAISE(ABORT, 'posted entries cannot be deleted; reverse them instead');
END;

CREATE TRIGGER IF NOT EXISTS line_no_insert_posted
BEFORE INSERT ON journal_lines
WHEN (SELECT status FROM journal_entries WHERE id = NEW.entry_id) = 'posted'
BEGIN
    SELECT RAISE(ABORT, 'lines of posted entries cannot be changed');
END;

CREATE TRIGGER IF NOT EXISTS line_no_update_posted
BEFORE UPDATE ON journal_lines
WHEN (SELECT status FROM journal_entries WHERE id = OLD.entry_id) = 'posted'
  OR (SELECT status FROM journal_entries WHERE id = NEW.entry_id) = 'posted'
BEGIN
    SELECT RAISE(ABORT, 'lines of posted entries cannot be changed');
END;

CREATE TRIGGER IF NOT EXISTS line_no_delete_posted
BEFORE DELETE ON journal_lines
WHEN (SELECT status FROM journal_entries WHERE id = OLD.entry_id) = 'posted'
BEGIN
    SELECT RAISE(ABORT, 'lines of posted entries cannot be changed');
END;

-- Changing an account's type after it has lines would rewrite past reports.
CREATE TRIGGER IF NOT EXISTS account_type_frozen
BEFORE UPDATE OF type ON accounts
WHEN NEW.type <> OLD.type
 AND EXISTS (SELECT 1 FROM journal_lines WHERE account_id = OLD.id)
BEGIN
    SELECT RAISE(ABORT, 'account type cannot change once the account has lines');
END;
