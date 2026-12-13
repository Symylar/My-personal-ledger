# Personal Ledger — Design

A small personal finance tracker on a double-entry ledger.
Python, SQLite, pytest; a simple local web UI on top.

| Part | Status |
|---|---|
| Back-end design (§2–§4) | **Approved** 2026-12-13 |
| Back-end additions for the UI (§5.7, slice 7b) | **Approved** 2026-12-13 |
| Web UI design (§5, rest) | **In review**: CSRF approach still open |
| Implementation | Back end (slices 0–7b) in progress on branch `backend` |

---

## 1. Requirements and decisions

**Rules the design must enforce**
- Five account types: asset, liability, equity, income, expense.
- A journal entry has a header (date, description) and two or more lines.
- Each line has an account and either a debit or a credit amount.
- An entry can only be posted if total debits equal total credits.
- Posted entries are never edited or deleted. Corrections are made with a reversing entry.
- Amounts are integers in the smallest currency unit, never floats.

**Decisions**

| Topic | Decision |
|---|---|
| Drafts | Keep. Entries go `draft → posted`; posting is guarded by the database. |
| Currency | Single currency, 2 decimal places. `12.34` is stored as `1234`. |
| Reversal date | Optional; defaults to today. |
| Interface | Simple local web UI (Flask), on top of a plain Python library. |
| Account names | Flat names only (e.g. `Groceries`, `Checking`); no hierarchy. |

**Principle: rules enforced twice.**
1. In Python, before any write, with clear errors (`UnbalancedEntryError: debits 5000 ≠ credits 4500`).
2. In SQLite (`CHECK` constraints + triggers) as a backstop, so even raw SQL cannot post an unbalanced entry or change a posted one.

---

## 2. Database schema

```sql
-- Every connection: PRAGMA foreign_keys = ON;  (SQLite defaults it OFF)

CREATE TABLE accounts (
    id          INTEGER PRIMARY KEY,
    name        TEXT    NOT NULL UNIQUE,
    type        TEXT    NOT NULL
                CHECK (type IN ('asset','liability','equity','income','expense')),
    created_at  TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE journal_entries (
    id                 INTEGER PRIMARY KEY,
    entry_date         TEXT    NOT NULL CHECK (date(entry_date) IS entry_date), -- strict YYYY-MM-DD
    description        TEXT    NOT NULL CHECK (length(trim(description)) > 0),
    status             TEXT    NOT NULL DEFAULT 'draft'
                       CHECK (status IN ('draft','posted')),
    posted_at          TEXT,
    reverses_entry_id  INTEGER UNIQUE REFERENCES journal_entries(id),
    CHECK ((status = 'posted') = (posted_at IS NOT NULL))
);

CREATE TABLE journal_lines (
    id          INTEGER PRIMARY KEY,
    entry_id    INTEGER NOT NULL REFERENCES journal_entries(id) ON DELETE CASCADE,
    account_id  INTEGER NOT NULL REFERENCES accounts(id) ON DELETE RESTRICT,
    debit       INTEGER NOT NULL DEFAULT 0 CHECK (typeof(debit)  = 'integer' AND debit  >= 0),
    credit      INTEGER NOT NULL DEFAULT 0 CHECK (typeof(credit) = 'integer' AND credit >= 0),
    CHECK ((debit > 0 AND credit = 0) OR (debit = 0 AND credit > 0))   -- exactly one side
);
CREATE INDEX ix_lines_entry   ON journal_lines(entry_id);
CREATE INDEX ix_lines_account ON journal_lines(account_id);
```

### Triggers

| Trigger | Fires on | Blocks when |
|---|---|---|
| `entry_post_guard` | `BEFORE UPDATE OF status` on entries, when `NEW.status='posted'` | fewer than 2 lines, or `SUM(debit) ≠ SUM(credit)` |
| `entry_no_update_posted` | `BEFORE UPDATE` on entries, when `OLD.status='posted'` | always |
| `entry_no_delete_posted` | `BEFORE DELETE` on entries, when `OLD.status='posted'` | always |
| `line_no_change_posted` | `BEFORE INSERT/UPDATE/DELETE` on lines | the parent entry is posted |
| `account_type_frozen` | `BEFORE UPDATE OF type` on accounts | the account has any lines |

### Why these choices
- **Separate `debit` / `credit` columns** match the rule "either a debit or a credit" and are enforceable by `CHECK`.
- **`typeof(...) = 'integer'`** stops SQLite's type affinity from quietly storing `12.5` as REAL.
- **`reverses_entry_id UNIQUE`**: an entry can be reversed at most once.
- **`ON DELETE RESTRICT`** on accounts: an account with lines cannot be deleted.
- **Frozen account type**: changing it would rewrite past reports.

---

## 3. Library modules and functions

```
ledger/
  db.py        connect(path) -> Connection        # sets foreign_keys, row_factory
               init_schema(conn)
  money.py     parse_amount(text: str) -> int      # "12.34" -> 1234 via Decimal; rejects "1.234"
               format_amount(minor: int) -> str    # 1234 -> "12.34"
  accounts.py  create_account(conn, name, type) -> int
               get_account(conn, id)
               list_accounts(conn, type=None)
  entries.py   Line(account_id, debit=0, credit=0) # frozen dataclass; validates itself
               validate_lines(lines) -> None       # pure: >=2 lines, one side each, ints, balanced
               create_draft(conn, date, description, lines) -> entry_id
               delete_draft(conn, entry_id)
               post_entry(conn, entry_id)          # validate, then status='posted', one txn
               record_entry(conn, date, desc, lines) -> entry_id   # draft + post, one txn
               reverse_entry(conn, entry_id, date=None, description=None) -> new_entry_id
               get_entry(conn, entry_id) -> Entry  # header + lines
  reports.py   account_balance(conn, account_id, as_of=None) -> int   # posted entries only
               trial_balance(conn, as_of=None) -> rows + totals
  errors.py    LedgerError > UnbalancedEntryError, PostedEntryImmutableError,
               InvalidAmountError, AlreadyReversedError, ...
```

### Rules inside the functions
- **Amounts must be integers.** `Line` rejects `float` and also `bool` (`True` is an `int` subclass in Python).
- **Balances use each account's normal side.** Assets and expenses: debits − credits. Liabilities, equity, income: credits − debits.
- **`reverse_entry`** requires a posted source entry. It copies every line with debit and credit swapped, sets `reverses_entry_id`, and posts the new entry in one transaction.
  - `date=None` → `date.today()`.
  - `description=None` → `"Reversal of #<id>: <original description>"`.
- **Only posted entries** count in balances and reports. Drafts never do.

---

## 4. Build order (back end)

Each slice is one small commit, leaves the suite green, and starts only after approval.

| # | Slice | Adds | Tests |
|---|---|---|---|
| 0 | Scaffold | `pyproject.toml`, pytest, in-memory `conn` fixture | `connect()` enables `foreign_keys`; schema creates cleanly |
| 1 | Money | `parse_amount`, `format_amount` | `"12.34"→1234`; `"0.10"+"0.20"` = exactly 30; rejects `"1.234"`, `"abc"`, floats, bools; round-trip |
| 2 | Accounts | `accounts` table, create/get/list | all 5 types accepted; `"revenue"` rejected in Python *and* raw SQL; duplicate name rejected |
| 3 | Draft entries | entries + lines tables, `Line`, `create_draft`, `delete_draft` | both/neither side, negative, float all fail (Python and raw SQL); unknown account fails FK; bad date rejected; draft delete cascades |
| 4 | Posting | `validate_lines`, `post_entry`, `record_entry`, `entry_post_guard` | balanced 2-line and 3-line posts; unbalanced rejected; 1 line rejected; raw `UPDATE ... status='posted'` on unbalanced draft blocked by trigger; `posted_at` set |
| 5 | Immutability | the "no change" triggers | raw `UPDATE`/`DELETE` on posted entry fails; change/delete/insert line on posted entry fails; drafts stay editable |
| 6 | Reversal | `reverse_entry` | sides swapped, link set; accounts net to zero; date defaults to today; second reversal → `AlreadyReversedError`; reversing a draft rejected |
| 7 | Reports | `account_balance`, `trial_balance`, `account_type_frozen` | drafts excluded; normal-side signs per type; trial balance debits = credits; A = L + E + (I − X); `as_of` cut-off |
| 8 | *(optional)* Property test | Hypothesis | random balanced entries + reversals keep the trial balance balanced |

Every rule in slices 3–5 is tested through the Python API **and** through raw SQL.

---


## 5. Web UI technical design (in review)

### 5.1 Stack

| Decision | Choice | Reason |
|---|---|---|
| Framework | **Flask** | Small, well-known, built-in test client |
| Rendering | **Server-side Jinja templates**, plain HTML forms | No build step; the app works without JavaScript |
| JavaScript | One small vanilla script on the entry form | Adds/removes lines and shows a live total. Convenience only; the server re-checks everything |
| CSRF protection | **Flask-WTF `CSRFProtect`** (only the CSRF part, no WTForms) | Any website open in your browser can send a POST to `127.0.0.1`, so a local-only app still needs it |
| Binding | `127.0.0.1` only, debug off by default | Personal, single-user, no login |
| Dependencies | `flask`, `flask-wtf`; dev: `pytest` (optional: `hypothesis`) | Kept minimal |

### 5.2 Project layout

```
pyproject.toml
src/ledger/
  db.py  money.py  accounts.py  entries.py  reports.py  errors.py   # library (§3)
  web/
    __init__.py      create_app(config=None) -> Flask
    db.py            get_conn() / close_conn(): one connection per request via flask.g
    forms.py         parse_entry_form(form) -> (date, description, lines, field_errors)
    filters.py       Jinja filters: money (format_amount), date
    routes/
      dashboard.py   accounts.py   entries.py   reports.py          # one Blueprint each
    templates/       base.html + one template per page, plus _entry_form.html
    static/          app.css, entry_form.js
tests/
  conftest.py        conn fixture (in-memory)
  test_*.py          library tests
  web/
    conftest.py      app + client fixtures (temp-file DB, CSRF off)
    test_*.py
```

**Layering rule:** the web layer never writes SQL. It imports only from `ledger.*` library modules. That way every rule in §2–§3 also applies to the UI, and the UI can't get around them.

### 5.3 Configuration and running

- `create_app(config)` reads `DATABASE` (default `instance/ledger.sqlite3`, can be overridden with the `LEDGER_DB` environment variable) and `SECRET_KEY`.
- `SECRET_KEY` is generated on first run and stored in `instance/secret_key` (git-ignored). The secret is never committed.
- `flask --app ledger.web init-db` creates the schema. `flask --app ledger.web run` serves on `127.0.0.1:5000`.
- Connections: `get_conn()` opens one per request using `ledger.db.connect()`, which turns on foreign keys. A `teardown_appcontext` hook closes it.

### 5.4 Routes

The pattern is POST/Redirect/GET: a successful POST redirects with a flash message, and a failed POST re-renders the form with errors.

| Method | Route | Library call | Success | Failure |
|---|---|---|---|---|
| GET | `/` | `totals_by_type`, `list_entries(limit=5)`, `count_drafts` | 200 | — |
| GET | `/accounts` | `list_accounts`, `balances_by_account` | 200 | — |
| POST | `/accounts` | `create_account` | → `/accounts` | 400, re-render |
| GET | `/entries?status=&account=` | `list_entries` | 200 | 400 on a bad filter value |
| GET | `/entries/new` | `list_accounts` | 200 | — |
| POST | `/entries` | `create_draft`, or `record_entry` if "Save & post" | → `/entries/<id>` | 400, re-render |
| GET | `/entries/<id>` | `get_entry` | 200 | 404 |
| GET | `/entries/<id>/edit` | `get_entry` | 200 | 404; 409 if posted |
| POST | `/entries/<id>/edit` | `update_draft` | → `/entries/<id>` | 400 re-render; 409 if posted |
| POST | `/entries/<id>/post` | `post_entry` | → `/entries/<id>` | 409 + flash with the reason |
| POST | `/entries/<id>/delete` | `delete_draft` | → `/entries` | 409 if posted |
| POST | `/entries/<id>/reverse` | `reverse_entry(date or None, description or None)` | → new entry | 409 if a draft or already reversed |
| GET | `/reports/trial-balance?as_of=` | `trial_balance` | 200 | 400 on a bad date |

All state changes are POST and protected by CSRF. There's no GET route that changes data.

### 5.5 How library errors become HTTP responses

One `errorhandler(LedgerError)` maps exception types to status codes:

| Exception | Status | Behaviour |
|---|---|---|
| `InvalidAmountError`, `UnbalancedEntryError`, validation errors | 400 | Re-render the form with the message and the values entered |
| `PostedEntryImmutableError`, `AlreadyReversedError`, posting or reversing in the wrong state | 409 | Redirect to the entry with an error flash |
| Entry or account not found | 404 | Plain 404 page |
| `sqlite3.IntegrityError` (the trigger backstop fired) | 409 | Logged as a bug, since Python validation should have caught it first. The user sees a generic message |

### 5.6 Entry form handling

- **Encoding:** the lines are sent as parallel arrays: `account_id[]`, `debit[]`, `credit[]`.
- **Parsing:** `parse_entry_form` takes the raw form and returns `(date, description, lines, field_errors)`. It's a pure function, so it can be unit tested without a request.
  - A row whose fields are all blank is dropped.
  - Amounts go through `parse_amount` and are never converted with `float()`.
  - A row with both debit and credit filled in, or with neither, is reported as an error on that row.
  - The date comes from `<input type="date">` and must be ISO `YYYY-MM-DD`. It defaults to today.
- **Draft vs post:** "Save draft" accepts an unbalanced or incomplete entry, but it still needs at least one valid line. "Save & post" requires `validate_lines` to pass.
- **Without JavaScript:** the server renders the existing lines plus 2 blank rows, and an "Add line" submit button re-renders the form with one more row. With JavaScript, rows are added on the page and totals update live.
- **Errors:** messages are shown per field and per row, with an overall message at the top for imbalance (e.g. "Debits 54.20 ≠ credits 50.00, difference 4.20").

### 5.7 Additions the UI needs from the back end (approved 2026-12-13)

The approved back-end design (§3) doesn't cover these. The UI needs them, and they'd be added as **slice 7b**, after Reports:

| Function | Module | Why |
|---|---|---|
| `update_draft(conn, entry_id, date, description, lines)` | entries | Edit-draft page. Replaces the header and all lines in one transaction; drafts only |
| `list_entries(conn, status=None, account_id=None, limit=None)` | entries | Journal and Dashboard lists, newest first, with total debit and reversal links |
| `count_drafts(conn)` | entries | Dashboard callout |
| `balances_by_account(conn, as_of=None)` | reports | Accounts page in one query instead of N calls to `account_balance` |
| `totals_by_type(conn, as_of=None)` | reports | Dashboard cards and the accounting-equation check |

Tests: `update_draft` refuses posted entries (in Python and through the trigger) and swaps all lines at once; the list and filter functions exclude or include the right rows; the totals match the per-account results from `account_balance`.

### 5.8 Testing strategy

- **Library:** pytest with an in-memory SQLite connection (§4).
- **Forms:** `parse_entry_form` is unit tested directly: blank rows, both sides filled, bad amounts, bad dates.
- **Web:** Flask `test_client()` against a temp-file DB (`tmp_path`), with CSRF turned off in the test config. The tests check status codes, redirects and flash messages, and that the DB matches what's expected after each POST.
- **CSRF:** one test runs with CSRF on and checks that a POST without a token returns 400 and changes nothing.
- **Immutability through HTTP:** POSTs to edit or delete a posted entry return 409, and the DB is unchanged.
- No browser automation. The JavaScript is only a convenience, and the server-side tests cover its behaviour.

### 5.9 Build order (web UI): after the back end, and only after approval

| # | Slice | Tests |
|---|---|---|
| 7b | Back-end additions (§5.7) | as listed in §5.7 |
| 9 | App factory, per-request DB, config, base layout, `init-db` command | app starts; every GET page returns 200; connection closed on teardown |
| 10 | Error handlers and CSRF | 404/409/400 mapping; CSRF rejection test |
| 11 | Accounts routes | create; invalid type and duplicate name return 400 with the message |
| 12 | Entry form: `parse_entry_form`, new, save draft, save & post | form unit tests; unbalanced post returns 400 and saves nothing |
| 13 | Entry detail actions: post, edit draft, delete draft, reverse | posted entries return 409 on edit and delete; reversal date defaults to today |
| 14 | Journal filters, Dashboard, Trial balance | filters return the right rows; totals match the `reports` functions |
| 15 | `entry_form.js` | manual check; the form still works with JavaScript off |

### 5.10 Open questions

1. ~~Back-end additions in §5.7~~: approved.
2. Is **Flask-WTF just for CSRF** OK, or would you prefer a hand-written session token so there's one fewer dependency?
3. ~~Account names~~: flat names only (decided 2026-12-13).
