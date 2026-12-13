-- Expense tracker tables. Additive only: nothing here changes the ledger's
-- own tables or triggers. Every statement is idempotent (IF NOT EXISTS).

-- A keyword maps to an expense or income account. Stored in canonical form: lowercase
-- a-z and 0-9 words separated by single spaces (see expenses.vocab).
CREATE TABLE IF NOT EXISTS keyword_rules (
    id          INTEGER PRIMARY KEY,
    keyword     TEXT    NOT NULL UNIQUE COLLATE NOCASE
                CHECK (keyword <> ''
                       AND keyword NOT GLOB '*[^a-z0-9 ]*'
                       AND keyword GLOB '*[a-z]*'
                       AND keyword = trim(keyword)
                       AND instr(keyword, '  ') = 0),
    account_id  INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    created_at  TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS ix_keyword_rules_account ON keyword_rules(account_id);

-- Exactly one row of settings.
CREATE TABLE IF NOT EXISTS expense_settings (
    id                    INTEGER PRIMARY KEY CHECK (id = 1),
    default_paid_from_id  INTEGER REFERENCES accounts(id) ON DELETE SET NULL
);

INSERT OR IGNORE INTO expense_settings (id) VALUES (1);

-- A rule must point at an expense or income account (§10.3). The first
-- version allowed expense accounts only; its triggers are dropped so that
-- existing ledgers pick up the new rule.
DROP TRIGGER IF EXISTS keyword_rule_insert_expense_only;
DROP TRIGGER IF EXISTS keyword_rule_update_expense_only;

CREATE TRIGGER IF NOT EXISTS keyword_rule_insert_category
BEFORE INSERT ON keyword_rules
WHEN coalesce((SELECT type FROM accounts WHERE id = NEW.account_id), '') NOT IN ('expense', 'income')
BEGIN
    SELECT RAISE(ABORT, 'keyword rules must point at an expense or income account');
END;

CREATE TRIGGER IF NOT EXISTS keyword_rule_update_category
BEFORE UPDATE OF account_id ON keyword_rules
WHEN coalesce((SELECT type FROM accounts WHERE id = NEW.account_id), '') NOT IN ('expense', 'income')
BEGIN
    SELECT RAISE(ABORT, 'keyword rules must point at an expense or income account');
END;

-- The default "paid from" account must be an asset or a liability.
CREATE TRIGGER IF NOT EXISTS paid_from_update_type
BEFORE UPDATE OF default_paid_from_id ON expense_settings
WHEN NEW.default_paid_from_id IS NOT NULL
 AND (SELECT type FROM accounts WHERE id = NEW.default_paid_from_id) NOT IN ('asset', 'liability')
BEGIN
    SELECT RAISE(ABORT, 'the default paid-from account must be an asset or liability account');
END;

CREATE TRIGGER IF NOT EXISTS paid_from_insert_type
BEFORE INSERT ON expense_settings
WHEN NEW.default_paid_from_id IS NOT NULL
 AND (SELECT type FROM accounts WHERE id = NEW.default_paid_from_id) NOT IN ('asset', 'liability')
BEGIN
    SELECT RAISE(ABORT, 'the default paid-from account must be an asset or liability account');
END;

-- The default "received into" account for income (§10.4): an asset account.
-- Its own one-row table, so no existing table has to be altered.
CREATE TABLE IF NOT EXISTS income_settings (
    id                        INTEGER PRIMARY KEY CHECK (id = 1),
    default_received_into_id  INTEGER REFERENCES accounts(id) ON DELETE SET NULL
);

INSERT OR IGNORE INTO income_settings (id) VALUES (1);

CREATE TRIGGER IF NOT EXISTS received_into_insert_type
BEFORE INSERT ON income_settings
WHEN NEW.default_received_into_id IS NOT NULL
 AND coalesce((SELECT type FROM accounts WHERE id = NEW.default_received_into_id), '') <> 'asset'
BEGIN
    SELECT RAISE(ABORT, 'the default received-into account must be an asset account');
END;

CREATE TRIGGER IF NOT EXISTS received_into_update_type
BEFORE UPDATE OF default_received_into_id ON income_settings
WHEN NEW.default_received_into_id IS NOT NULL
 AND coalesce((SELECT type FROM accounts WHERE id = NEW.default_received_into_id), '') <> 'asset'
BEGIN
    SELECT RAISE(ABORT, 'the default received-into account must be an asset account');
END;

-- An account used by a rule or a setting can't change to a type that breaks them.
-- Recreated each time so that existing ledgers get the current version.
DROP TRIGGER IF EXISTS expense_links_freeze_account_type;

CREATE TRIGGER expense_links_freeze_account_type
BEFORE UPDATE OF type ON accounts
WHEN NEW.type <> OLD.type
BEGIN
    SELECT RAISE(ABORT, 'account is used by keyword rules, so it must stay an expense or income account')
    WHERE NEW.type NOT IN ('expense', 'income')
      AND EXISTS (SELECT 1 FROM keyword_rules WHERE account_id = OLD.id);
    SELECT RAISE(ABORT, 'account is the default paid-from account, so it must stay an asset or liability')
    WHERE NEW.type NOT IN ('asset', 'liability')
      AND EXISTS (SELECT 1 FROM expense_settings WHERE default_paid_from_id = OLD.id);
    SELECT RAISE(ABORT, 'account is the default received-into account, so it must stay an asset')
    WHERE NEW.type <> 'asset'
      AND EXISTS (SELECT 1 FROM income_settings WHERE default_received_into_id = OLD.id);
END;
