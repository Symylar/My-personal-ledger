-- Users who may sign in to the web app (DESIGN.md §11). Additive only:
-- nothing here touches the ledger's own tables. Idempotent (IF NOT EXISTS).

CREATE TABLE IF NOT EXISTS users (
    id             INTEGER PRIMARY KEY,
    -- Unique ignoring case; stored as typed, trimmed.
    username       TEXT    NOT NULL UNIQUE COLLATE NOCASE
                   CHECK (length(username) BETWEEN 1 AND 64
                          AND username NOT GLOB '*[^A-Za-z0-9._@-]*'),
    -- Only a salted hash, as made by werkzeug.security.generate_password_hash:
    -- "method$salt$hash". Backstop against storing a plain password.
    password_hash  TEXT    NOT NULL
                   CHECK (password_hash GLOB '?*$?*$?*' AND length(password_hash) >= 40),
    created_at     TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);
