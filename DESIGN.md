# Personal Ledger: Design

A small personal finance tracker on a double-entry ledger.
Python, SQLite and pytest, with a command-line tool and a simple local web UI on top.

| Part | Status |
|---|---|
| Back-end design (§2–§4) | **Approved** 2026-12-13, with changes: CLI required, reversal dated the day it's made, starter chart of accounts |
| CLI (§5) | **Approved** as a required slice |
| Web UI (§6) | Design approved, including Flask-WTF for CSRF (2026-12-13). Not started |
| Implementation | **Complete.** Back end, CLI and property tests (slices 0–11) on `main`. Web UI (slices 12–18) on branch `web-ui`. 347 tests |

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
| Drafts | Keep. Entries go `draft → posted`, and the database guards the posting step. |
| Currency | One currency, 2 decimal places. `12.34` is stored as `1234`. |
| Reversal date | **Always the day the reversal is made** (today). Never the original entry's date, and the caller can't choose it. |
| Account names | Flat names only (e.g. `Groceries`, `Checking`), no hierarchy. |
| Starter accounts | A personal-finance chart of accounts can be seeded (§3.1). |
| Interfaces | A Python library, a **command-line tool (required)**, and a simple local web UI (Flask). |

**Rules are enforced twice.**
1. In Python, before any write, with clear errors (`UnbalancedEntryError: debits 50.00 ≠ credits 45.00`).
2. In SQLite (`CHECK` constraints and triggers) as a backstop, so even raw SQL can't post an unbalanced entry or change a posted one.

### Out of scope

- **Multi-currency.** One currency only. No exchange rates and no per-currency balancing.
- **Tax.** No tax categories, tax calculations or tax reports.
- **Period close.** No closing of months or years, no locked periods and no transfer of income and expenses into equity. Reports compute from all posted entries up to an optional `as_of` date.

---

## 2. Database schema

```sql
-- Every connection: PRAGMA foreign_keys = ON;  (SQLite defaults it OFF)

CREATE TABLE accounts (
    id          INTEGER PRIMARY KEY,
    name        TEXT    NOT NULL UNIQUE COLLATE NOCASE   -- D1: unique ignoring case
                CHECK (length(trim(name)) > 0),          -- D2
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
| `entry_insert_as_draft` | `BEFORE INSERT` on entries | `NEW.status <> 'draft'`. Every entry must start as a draft, so the post guard always runs |
| `entry_post_guard` | `BEFORE UPDATE OF status` on entries, when `NEW.status='posted'` | fewer than 2 lines, or `SUM(debit) ≠ SUM(credit)` |
| `entry_no_update_posted` | `BEFORE UPDATE` on entries, when `OLD.status='posted'` | always |
| `entry_no_delete_posted` | `BEFORE DELETE` on entries, when `OLD.status='posted'` | always |
| `line_no_change_posted` | `BEFORE INSERT/UPDATE/DELETE` on lines | the parent entry is posted |
| `account_type_frozen` | `BEFORE UPDATE OF type` on accounts | the account has any lines |

### Why these choices
- **Separate `debit` and `credit` columns** match the rule "either a debit or a credit" word for word, and a `CHECK` can enforce it.
- **`typeof(...) = 'integer'`** stops SQLite's type affinity from quietly storing `12.5` as a REAL.
- **`reverses_entry_id UNIQUE`**: an entry can be reversed at most once.
- **`ON DELETE RESTRICT`** on accounts: an account with lines can't be deleted.
- **Account type frozen once used**: changing it would rewrite past reports.
- **`entry_insert_as_draft`**: without it, raw SQL could insert an entry that is already posted and has no lines, which would get around the post guard.

---

## 3. Library modules and functions

```
src/ledger/
  db.py        connect(path) -> Connection        # foreign keys on, autocommit, sqlite3.Row
               init_schema(conn)                  # idempotent
               transaction(conn)                  # context manager; nested use joins the outer one
  money.py     parse_amount(text: str) -> int     # "12.34" -> 1234 via Decimal; rejects "1.234"
               format_amount(minor: int, *, thousands=False) -> str   # 1234 -> "12.34"
  accounts.py  create_account(conn, name, type) -> int
               get_account(conn, id)
               get_account_by_name(conn, name)    # used by the CLI
               list_accounts(conn, type=None)
  seed.py      STARTER_ACCOUNTS                   # (name, type) pairs, §3.1
               seed_chart_of_accounts(conn) -> int   # creates the missing ones, returns the count
  entries.py   Line(account_id, debit=0, credit=0) # frozen dataclass; checks itself
               validate_lines(lines) -> None      # pure: >=2 lines, one side each, ints, balanced
               create_draft(conn, date, description, lines) -> entry_id
               delete_draft(conn, entry_id)
               post_entry(conn, entry_id)         # validate, then status='posted', one transaction
               record_entry(conn, date, desc, lines) -> entry_id   # draft + post, one transaction
               reverse_entry(conn, entry_id, description=None) -> new_entry_id
               get_entry(conn, entry_id) -> Entry # header + lines + reversal links
  reports.py   account_balance(conn, account_id, as_of=None) -> int   # posted entries only
               trial_balance(conn, as_of=None) -> rows + totals
  errors.py    LedgerError > InvalidAmountError, InvalidAccountError, AccountNotFoundError,
               InvalidEntryError > UnbalancedEntryError, EntryNotFoundError,
               PostedEntryImmutableError, EntryNotPostedError, AlreadyReversedError
```

### Rules inside the functions
- **Amounts must be integers.** `Line` rejects `float` and also `bool` (`True` is a subclass of `int` in Python).
- **Balances use each account's normal side.** Assets and expenses: debits − credits. Liabilities, equity and income: credits − debits.
- **How `reverse_entry` works.**
  - The source entry must be posted (`EntryNotPostedError` otherwise) and not already reversed (`AlreadyReversedError`).
  - It copies every line with debit and credit swapped, sets `reverses_entry_id`, and posts the new entry in one transaction.
  - **The date is always today**, the day the reversal is made. It has no date parameter. The library reads today's date through a single internal `_today()` function, so tests can pin the date.
  - `description=None` means the description becomes `"Reversal of #<id>: <original description>"`.
  - Only Python enforces the today rule. SQLite's `date('now')` is in UTC, which would disagree with your local date around midnight.
- **Only posted entries** count in balances and reports. Drafts never do.

### 3.1 Starter chart of accounts (seed data)

`seed_chart_of_accounts(conn)` creates these flat-named accounts. It skips any name that already exists, so it's safe to run more than once, and it returns how many accounts it created. It's a starting point: you can add your own accounts afterwards.

| Type | Accounts |
|---|---|
| asset | Checking, Savings, Cash |
| liability | Credit Card, Loans |
| equity | Opening Balance |
| income | Salary, Interest, Other Income |
| expense | Rent, Groceries, Utilities, Transport, Dining Out, Health, Insurance, Phone & Internet, Entertainment, Shopping, Other Expenses |

**Opening Balance** (equity) is where starting balances go. For example, to record $1,000 already in checking: debit Checking 1,000.00, credit Opening Balance 1,000.00.

---

## 4. Build order: back end and CLI

Each slice is one small commit and leaves the test suite green. **I stop after every slice, show the tests passing, explain what was built, and wait for your go-ahead.**

| # | Slice | Adds | Tests |
|---|---|---|---|
| 0 | Scaffold ✅ | `pyproject.toml`, pytest, `connect`, `init_schema`, `transaction`, in-memory `conn` fixture | foreign keys on; rows readable by column name; schema can be applied twice; transactions commit, roll back, and nest |
| 1 | Money ✅ | `parse_amount`, `format_amount` | `"12.34"→1234`; `"0.10"+"0.20"` = exactly 30; rejects `"1.234"`, `"abc"`, floats and bools; parse/format round-trip |
| 2 | Accounts ✅ | `accounts` table; create, get, get by name, list | all 5 types accepted; `"revenue"` rejected in Python *and* by raw SQL; duplicate and empty names rejected |
| 3 | Starter chart of accounts ✅ | `seed.py` | creates every listed account with the right type; covers all 5 types; names are flat; a second run creates 0; existing names are left alone |
| 4 | Draft entries ✅ | entries and lines tables, `Line`, `create_draft`, `delete_draft`, `get_entry` | both sides, neither side, negative or float amounts fail (in Python and raw SQL); unknown account fails; bad date rejected; deleting a draft deletes its lines |
| 5 | Posting ✅ | `validate_lines`, `post_entry`, `record_entry`, `entry_insert_as_draft`, `entry_post_guard` | balanced 2-line and 3-line entries post; unbalanced rejected; 1 line rejected; a raw `UPDATE ... status='posted'` on an unbalanced draft is blocked by the trigger; inserting an entry as posted is blocked; `posted_at` is set |
| 6 | Immutability ✅ | the "no change" triggers | raw `UPDATE`/`DELETE` on a posted entry fails; changing, deleting or inserting a line on a posted entry fails; drafts stay editable |
| 7 | Reversal ✅ | `reverse_entry` | sides swapped and link set; affected accounts net to zero; **an entry dated 2026-01-05 reversed on 2026-12-13 gets the date 2026-12-13, not 2026-01-05**; a second reversal raises `AlreadyReversedError`; reversing a draft is rejected |
| 8 | Reports ✅ | `account_balance`, `trial_balance`, `account_type_frozen` | drafts excluded; normal-side signs correct per type; trial balance debits = credits; assets = liabilities + equity + (income − expenses); `as_of` cut-off |
| 9 | Report queries for the interfaces ✅ | §6.7 functions | as listed in §6.7 |
| 10 | **CLI (required)** ✅ | `cli.py`, §5 | see §5.3 |
| 11 ✅ | Property test (approved 2026-12-13) | Hypothesis (dev dependency only) | random balanced entries plus reversals always keep the trial balance balanced |

Every rule in slices 4–6 is tested twice: through the Python API **and** through raw SQL.

---

## 5. Command-line tool (required)

### 5.1 Decisions
- Built on the standard library's **`argparse`**, so it adds no dependencies. It's installed as a `ledger` console command (`[project.scripts] ledger = "ledger.cli:main"`).
- The database is chosen with `--db PATH`, then the `LEDGER_DB` environment variable, then `ledger.sqlite3` in the current folder.
- **The CLI only calls library functions.** It never writes SQL, so every rule applies here too.
- Accounts are referred to **by name** (flat names make this easy). Amounts are typed as text (`54.20`) and converted with `parse_amount`.
- Exit codes: `0` success; `1` a `LedgerError` (one-line message on stderr, no traceback); `2` bad usage (argparse).
- `main(argv=None) -> int` takes an argument list, so tests can call it directly.

### 5.2 Commands

```
ledger init [--seed]                       create the schema; --seed adds the starter chart of accounts
ledger accounts list [--type TYPE]         name, type, balance
ledger accounts add NAME TYPE
ledger entry add --date YYYY-MM-DD --desc TEXT
                 --debit ACCOUNT AMOUNT [--debit ...]
                 --credit ACCOUNT AMOUNT [--credit ...]
                 [--draft]                 posts by default; --draft saves without posting
ledger entry show ID
ledger entry post ID
ledger entry delete ID                     drafts only
ledger entry reverse ID [--desc TEXT]      dated today, always
ledger journal [--status draft|posted] [--account NAME] [--limit N]
ledger balance ACCOUNT [--as-of YYYY-MM-DD]
ledger trial-balance [--as-of YYYY-MM-DD]
```

Example:
```
$ ledger entry add --date 2026-12-12 --desc "Groceries at market" \
      --debit Groceries 54.20 --credit Checking 54.20
Posted entry #18
$ ledger entry add --date 2026-12-12 --desc "Oops" --debit Groceries 50 --credit Checking 45
error: debits 50.00 ≠ credits 45.00
```

### 5.3 Tests (slice 10)
- These call `main([...])` with a temp-file DB and capture output (`capsys`).
- `init --seed` creates the starter accounts, and running it again changes nothing.
- `entry add` posts a balanced entry; an unbalanced one exits 1 with the message and saves nothing; `--draft` saves a draft.
- An unknown account name or a bad amount exits 1 with a clear message.
- `entry reverse` creates a reversal dated today (pinned in the test).
- `entry delete` on a posted entry exits 1.
- `balance` and `trial-balance` print the same figures as the `reports` functions.
- Bad usage exits 2.

---

## 6. Web UI technical design

### 6.1 Stack

| Decision | Choice | Reason |
|---|---|---|
| Framework | **Flask** | Small, well-known, built-in test client |
| Rendering | **Server-side Jinja templates**, plain HTML forms | No build step; the app works without JavaScript |
| JavaScript | One small vanilla script on the entry form | Adds/removes lines and shows a live total. Convenience only; the server re-checks everything |
| CSRF protection | **Flask-WTF `CSRFProtect`** (only the CSRF part, no WTForms), **approved 2026-12-13** | Any website open in your browser can send a POST to `127.0.0.1`, so a local-only app still needs it |
| Binding | `127.0.0.1` only, debug off by default | Personal, single-user, no login |
| Dependencies | `flask`, `flask-wtf`; dev: `pytest` (optional: `hypothesis`) | Kept minimal |

### 6.2 Project layout

```
pyproject.toml
src/ledger/
  db.py  money.py  accounts.py  seed.py  entries.py  reports.py  errors.py  cli.py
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
  conftest.py        in-memory conn fixture
  test_*.py          library and CLI tests
  web/
    conftest.py      app + client fixtures (temp-file DB, CSRF off)
    test_*.py
```

**Layering rule:** the CLI and the web layer never write SQL. They import only from the `ledger.*` library modules.

### 6.3 Configuration and running

- `create_app(config)` reads `DATABASE` (default `instance/ledger.sqlite3`, which the `LEDGER_DB` environment variable overrides) and `SECRET_KEY`.
- `SECRET_KEY` is generated on first run and stored in `instance/secret_key`, which is git-ignored. It is never committed.
- `flask --app ledger.web init-db [--seed]` creates the schema. `flask --app ledger.web run` serves on `127.0.0.1:5000`.
- `get_conn()` opens one connection per request with `ledger.db.connect()`. A `teardown_appcontext` hook closes it.

### 6.4 Routes

The pattern is POST/Redirect/GET: a successful POST redirects with a flash message, and a failed POST re-renders the form with errors.

| Method | Route | Library call | Success | Failure |
|---|---|---|---|---|
| GET | `/` | `totals_by_type`, `list_entries(limit=5)`, `count_drafts` | 200 | — |
| GET | `/accounts` | `list_accounts`, `balances_by_account` | 200 | — |
| POST | `/accounts` | `create_account` | → `/accounts` | 400, re-render |
| GET | `/entries?status=&account=` | `list_entries` | 200 | 400 on a bad filter value |
| GET | `/entries/new` | `list_accounts` | 200 | — |
| POST | `/entries` | `create_draft`, or `record_entry` for "Save & post" | → `/entries/<id>` | 400, re-render |
| GET | `/entries/<id>` | `get_entry` | 200 | 404 |
| GET | `/entries/<id>/edit` | `get_entry` | 200 | 404; 409 if posted |
| POST | `/entries/<id>/edit` | `update_draft` | → `/entries/<id>` | 400 re-render; 409 if posted |
| POST | `/entries/<id>/post` | `post_entry` | → `/entries/<id>` | 409 + flash with the reason |
| POST | `/entries/<id>/delete` | `delete_draft` | → `/entries` | 409 if posted |
| POST | `/entries/<id>/reverse` | `reverse_entry(description or None)`, dated today | → new entry | 409 if a draft or already reversed |
| GET | `/reports/trial-balance?as_of=` | `trial_balance` | 200 | 400 on a bad date |

All state changes are POST and protected by CSRF. No GET route changes data. The reverse form has no date field; it shows "Dated today (YYYY-MM-DD)".

### 6.5 How library errors become HTTP responses

| Exception | Status | Behaviour |
|---|---|---|
| `InvalidAmountError`, `InvalidEntryError`, `UnbalancedEntryError`, `InvalidAccountError` | 400 | Re-render the form with the message and the values entered |
| `PostedEntryImmutableError`, `EntryNotPostedError`, `AlreadyReversedError` | 409 | Redirect to the entry with an error flash |
| `EntryNotFoundError`, `AccountNotFoundError` | 404 | Plain 404 page |
| `sqlite3.IntegrityError` (the trigger backstop fired) | 409 | Logged as a bug, since Python validation should have caught it first. The user sees a generic message |

### 6.6 Entry form handling

- The lines are sent as parallel arrays: `account_id[]`, `debit[]`, `credit[]`.
- `parse_entry_form` is a pure function, so it can be unit tested without a request.
  - A row whose fields are all blank is dropped.
  - Amounts go through `parse_amount`, never `float()`.
  - A row with both debit and credit filled in, or neither, is reported as an error on that row.
- The date comes from `<input type="date">` and must be ISO `YYYY-MM-DD`. It defaults to today.
- "Save draft" accepts an unbalanced entry, but it still needs at least one valid line. "Save & post" requires `validate_lines` to pass.
- **Without JavaScript:** the server renders the existing lines plus 2 blank rows, and an "Add line" submit button re-renders the form with one more row. **With JavaScript:** rows are added on the page and the totals update live.

### 6.7 Back-end additions for the interfaces (approved 2026-12-13, slice 9)

| Function | Module | Why |
|---|---|---|
| `update_draft(conn, entry_id, date, description, lines)` | entries | Edit-draft page. Replaces the header and all lines in one transaction; drafts only |
| `list_entries(conn, status=None, account_id=None, limit=None)` | entries | Journal and Dashboard lists, plus `ledger journal`. Newest first, with total debit and reversal links |
| `count_drafts(conn)` | entries | Dashboard callout |
| `balances_by_account(conn, as_of=None)` | reports | Accounts page and `ledger accounts list` in one query |
| `totals_by_type(conn, as_of=None)` | reports | Dashboard cards and the accounting-equation check |

Tests: `update_draft` refuses posted entries (in Python and through the trigger) and replaces all lines at once; the list and filter functions return the right rows; the totals match the per-account results from `account_balance`.

### 6.8 Testing strategy

- **Library:** pytest with an in-memory SQLite connection.
- **Forms:** `parse_entry_form` is unit tested directly.
- **Web:** Flask `test_client()` against a temp-file DB, with CSRF off in the test config. The tests check status codes, redirects, flash messages, and the database contents after each POST.
- **CSRF:** one test runs with CSRF on and checks that a POST without a token returns 400 and changes nothing.
- **Immutability through HTTP:** POSTs to edit or delete a posted entry return 409, and the database is unchanged.
- No browser automation.

### 6.9 Build order (web UI): after the back end and CLI, each slice after a go-ahead

| # | Slice | Tests |
|---|---|---|
| 12 ✅ | App factory, per-request DB, config, base layout, `init-db` command | app starts; every GET page returns 200; connection closed on teardown |
| 13 ✅ | Error handlers and CSRF | 404/409/400 mapping; CSRF rejection |
| 14 ✅ | Accounts routes | create; invalid type and duplicate name return 400 with the message |
| 15 ✅ | Entry form: `parse_entry_form`, new, save draft, save & post | form unit tests; unbalanced post returns 400 and saves nothing |
| 16 ✅ | Entry detail actions: post, edit draft, delete draft, reverse | posted entries return 409 on edit and delete; reversal dated today |
| 17 ✅ | Journal filters, Dashboard, Trial balance | filters return the right rows; totals match the `reports` functions |
| 18 ✅ | `entry_form.js` | manual check; the form still works with JavaScript off |

### 6.10 Open questions

1. ~~CSRF approach~~: Flask-WTF `CSRFProtect` (decided 2026-12-13).

---

## 7. Decision log (decisions made during the build)

The user asked me (2026-12-13) to make build decisions on my own for a 30-minute session and to record each one here for review. **All of D1–D36 were reviewed and approved by the user on 2026-12-13.**

| # | Slice | Decision | Why | Alternative not taken |
|---|---|---|---|---|
| D1 | 2 | Account names are **unique ignoring letter case** (`name ... UNIQUE COLLATE NOCASE`), and `get_account_by_name` ignores case. The spelling you typed is what gets stored. | "Groceries" and "groceries" as two accounts would be confusing, and the CLI refers to accounts by name, so being forgiving about case helps. | Case-sensitive names (SQLite's default) |
| D2 | 2 | Leading and trailing spaces in account names are trimmed. Empty names are rejected in Python **and** by a database `CHECK (length(trim(name)) > 0)`. | Same "enforce twice" principle as every other rule. | Python-only check |
| D3 | 3 | Seeding skips any starter name that already exists (ignoring case), **even if the existing account has a different type**. Seeding runs in one transaction. | Seeding must never change or fail on your own data. All-or-nothing keeps it clean if something goes wrong halfway. | Raise an error when the type differs |
| D4 | 3 | Seeding is never automatic. It runs only when asked (`ledger init --seed`, `init-db --seed`). | An empty ledger stays empty unless you want the starter set. | Seed on first run |
| D5 | 4 | `create_draft` accepts **any number of lines, even none**. Only posting requires at least 2 balanced lines. The web form still asks for at least one line (§6.6). | A draft is a work in progress, so the library shouldn't block saving one. Posting is where the rules apply. | Require ≥1 line in the library |
| D6 | 4 | Dates are accepted as a Python `date` or strict `YYYY-MM-DD` text, with surrounding spaces trimmed. A `datetime` is rejected, and so are compact forms like `20261213`, even though Python's `date.fromisoformat` accepts them. | One unambiguous format matches the database `CHECK`. Silently cutting the time off a datetime could hide bugs. | Accept datetimes and drop the time |
| D7 | 4 | Unknown accounts are checked in Python before inserting, and raise `AccountNotFoundError` naming the id. The foreign key is the backstop. | A clear error instead of SQLite's generic "FOREIGN KEY constraint failed". | Rely on the foreign key only |
| D8 | 4 | SQLite stores a whole-number float such as `12.0`, sent through raw SQL, as the integer `12` (its column-type conversion), so the `typeof` check passes. Fractions (`12.5`, `"12.50"`) are rejected. A test documents this. | No value is lost, and the Python layer rejects all floats anyway. | `STRICT` tables (would also stop this, but change several other behaviours) |
| D9 | 5 | `posted_at` is a UTC timestamp, `YYYY-MM-DDTHH:MM:SSZ`, set by SQLite at the moment of posting. | It records when something happened, not which accounting day it belongs to, so UTC is unambiguous. | Local time |
| D10 | 5 | One entry may use the same account on several lines, even on both sides. | Splits like "two grocery receipts on one card payment" are normal, and balance is all that matters. | Reject duplicate accounts |
| D11 | 5 | `UnbalancedEntryError` is a subclass of `InvalidEntryError` and carries `.debits` and `.credits`. Its message looks like `debits 50.00 ≠ credits 45.00 (difference 5.00)`. | Callers can catch the broad error or the specific one. The UI can show the difference. | A flat, unrelated error class |
| D12 | 5 | `record_entry` validates the lines **before** opening a transaction, then creates and posts inside one transaction. | Common mistakes fail fast without touching the database. Anything that fails later still rolls back completely. | Validate only inside the transaction |
| D13 | 5 | The `entry_insert_as_draft` trigger also rejects an insert that sets `posted_at`. | A draft with a `posted_at` would break the status/`posted_at` pairing (also blocked by a `CHECK`); this gives a clearer message. | Rely on the `CHECK` only |
| D14 | 6 | `line_no_change_posted` in §2 is three triggers: `line_no_insert_posted`, `line_no_update_posted` and `line_no_delete_posted`. An SQLite trigger fires on one kind of event only. The update trigger checks both the old and the new parent entry, so a line can't be moved into or out of a posted entry. | Closes the "move a line" loophole. | One trigger per table (not possible in SQLite) |
| D15 | 6 | Trigger messages say what to do instead, e.g. `posted entries cannot be changed; reverse them instead`. | Anyone hitting the backstop from raw SQL learns the right fix. | Bare "not allowed" |
| D16 | 7 | "Today" means **your computer's local date** (`date.today()`), read through one internal function, `ledger.entries._today()`. Tests replace that function to pin the date. | The reversal should carry the date you'd write on paper. One place to read the clock keeps tests exact. | UTC date; passing a clock object around |
| D17 | 7 | A reversal **can itself be reversed**. That re-applies the original, and each entry can still be reversed only once. | It's an ordinary posted entry, and "undo the undo" is legitimate. The `UNIQUE` link stops double reversals. | Forbid reversing a reversal |
| D18 | 7 | A test checks that `reverse_entry` has no `date` or `entry_date` parameter. | Guards the "always today" rule against someone adding a date parameter later. | Rely on code review |
| D19 | 7 | Reversing a draft raises `EntryNotPostedError` ("edit or delete it instead"). | A draft hasn't affected any balance, so there is nothing to reverse. | Allow it and delete the draft |
| D20 | 8 | The trial balance **includes accounts with a zero balance** (both columns 0) and is sorted by type (asset, liability, equity, income, expense), then by name. Screens may hide the zero rows. | The library returns complete data; hiding is a display choice. The order matches how balance sheets read. | Leave out zero rows in the library |
| D21 | 8 | `as_of` **includes** entries dated on that day (`entry_date <= as_of`). | "Balance as of 31 Dec" normally includes 31 Dec. | Exclusive cut-off |
| D22 | 8 | An account's type freezes once it has **any** line, even one in a draft. | Simpler and safer. A draft could be posted moments later. | Freeze only once a posted line exists |
| D23 | 8 | Renaming an account stays allowed, even after it's used, but there's no library function for it yet. | A name is a label; changing it rewrites nothing. A `rename_account` function can come when a screen needs it. | Freeze names too |
| D24 | 8 | Balances come from one SQL query that totals posted lines per account (`_TOTALS_SQL`), shared by `account_balance` and `trial_balance` (and by slice 9). | One definition of "posted, up to as_of", so the reports can't disagree. | Separate queries per function |
| D25 | 9 | `list_entries` sorts **newest first by entry date, then by id**. "Newest" means the accounting date, not when the entry was typed in. | Matches how you read a journal. The id breaks ties for entries on the same day. | Sort by id only |
| D26 | 9 | An entry's "amount" in listings is its total debits (`total_debit`). Drafts may be unbalanced, so for them it's only the debit side. | One clear number per row. | Show both debits and credits |
| D27 | 9 | `list_entries(account_id=...)` returns entries with **any** line on that account. The account isn't checked to exist, so an unknown id just gives an empty list. | It's a filter, not a lookup, and screens pass ids from the account list. | Raise `AccountNotFoundError` |
| D28 | 9 | `update_draft` replaces all lines (delete, then insert) inside one transaction, rather than working out line-by-line changes. | Simple and atomic, and drafts have no history worth keeping. | Diff and patch individual lines |
| D29 | 10 | Every CLI command except `init` **refuses to run if the ledger file doesn't exist** ("run `ledger init` first"). | A mistyped `--db` path would otherwise quietly create a new, empty ledger. | Create the file on any command |
| D30 | 10 | `ledger entry add --date` is **optional and defaults to today**. | Most entries are recorded on the day. The design listed it as required; this is friendlier and changes no rules. | Required `--date` |
| D31 | 10 | `--debit`/`--credit` take `ACCOUNT AMOUNT` pairs and can repeat. Lines are saved debits first, then credits. Account names ignore case (D1). Amounts accept `1,488.75`. | Readable on one line, and splits work naturally. | A single `--line ACCOUNT:SIDE:AMOUNT` format |
| D32 | 10 | The account type in `ledger accounts add` is checked by argparse (`choices`). A wrong type is a usage error (exit 2) that lists the valid types. | argparse's message already lists the five types. | Exit 1 via the library error |
| D33 | 10 | `ledger trial-balance` hides zero-balance accounts unless `--all` is given (the display choice from D20). | Keeps the starter chart's 20 accounts from flooding the report. | Always show every account |
| D34 | 10 | Output never crashes on characters the console can't show. Error messages swap `≠` for `!=` on consoles that can't display it (Windows pipes use cp1252). | Found during a real smoke run: piped output showed `?`. | Plain-ASCII messages everywhere |
| D35 | 10 | The CLI catches `LedgerError` (exit 1, one line on stderr) and `sqlite3.DatabaseError` (exit 1, "database problem: ..."). No tracebacks for expected errors. | Clean messages for people, and the trigger backstop still gives a readable error. | Let unexpected database errors raise |
| D36 | 10 | Also runnable as `python -m ledger`. The `ledger` command is installed with `pip install -e .`. | Works without the console script on PATH. | Console script only |

### Notes for review

- **What to look at first:** D1 (case-insensitive names), D17 (a reversal can be reversed), D22 (account type freezes once used, even by a draft), D29–D30 (CLI behaviour). These are the ones most likely to differ from what you'd choose.
- **Additions beyond the approved design:** `entry_insert_as_draft` (already noted in §2), the account-name `CHECK` (D2), `normal_balance()` exposed as a helper in `reports`, `python -m ledger` (D36).
- **Branch `wip/slices-2-3`** holds the early, unreviewed versions of slices 2–3 from before the one-slice-at-a-time rule. Everything useful from it is now on `backend`, so it can be deleted.
- **Next up:** slice 11 (optional property test) and the web UI, slices 12–18. CSRF is decided (Flask-WTF). I'll stop again before starting either.
- **Try it:** `.venv\Scripts\ledger init --seed`, then `ledger entry add --desc "Groceries" --debit Groceries 54.20 --credit Checking 54.20`, `ledger journal`, `ledger trial-balance`. Run the tests with `.venv\Scripts\python -m pytest`.
| D37 | 11 | The property test builds 150 random ledgers per run (up to 12 entries each). Entries are posted, saved as drafts, or posted and then reversed. Every ledger must keep: trial balance balanced; assets = liabilities + equity + income − expenses; each balance equal to the sum of posted, unreversed entries only. A second property checks the amount text round trip for any integer up to ±10¹⁵. | Finds edge cases hand-written examples miss, at a cost of about 1 second. | Hand-written examples only |
| D38 | 12 | **The web UI and the CLI use the same ledger file by default**: `$LEDGER_DB`, or else `ledger.sqlite3` in the current folder (`DEFAULT_DB` now lives in `ledger.db`). This replaces `instance/ledger.sqlite3` from §6.3. | Entries added in the terminal show up in the browser and the other way round. Two different defaults would have meant two separate ledgers by accident. | Keep `instance/ledger.sqlite3` |
| D39 | 12 | The web secret key is stored **next to the ledger file** (`ledger.sqlite3` → `ledger.secret_key`), created on first run, and git-ignored (`*.secret_key`). This replaces `instance/secret_key`. | Flask's instance folder lands somewhere surprising for an installed `src/` package. Keeping the key beside the ledger is predictable. | Flask instance folder |
| D40 | 12 | If the ledger file doesn't exist, every page shows **"No ledger yet"** with the two commands that create one (HTTP 503). Browsing never creates the file. | Same reason as D29: a wrong path shouldn't silently start an empty ledger. | Create the file automatically |
| D41 | 12 | `python -m ledger.web` serves on `127.0.0.1:5000` with debug off. `flask --app ledger.web run` also works. Flask is now a runtime dependency. | One short command; local only, as designed. | Console script `ledger-web` |
| D42 | 12 | Until slice 17, the home page shows simple counts (accounts, entries, drafts waiting). Nav links appear only as their pages are built, so there are no dead links in between. | Something real to look at from the first web slice. | A placeholder page |
| D43 | 13 | Error pages are shared (`error.html`): 404 "Not found", 409 "Not allowed", 400 "Something isn't right", and a CSRF failure shows **"Form expired: reload and try again"** (400). Forms catch their own errors and re-render with your values (slices 14–16); these handlers are the fallback. | One consistent look for every failure. The CSRF message tells a person what to do instead of "Bad Request". | Flask's default error pages |
| D44 | 13 | CSRF protection is on for every POST in normal use. Tests switch it off (`WTF_CSRF_ENABLED: False`), except dedicated tests that check a missing token is refused and a valid token is accepted. | Matches §6.8. | Send tokens in every test |
| D45 | 14 | After a successful form POST the app redirects with **303 See Other** (POST/Redirect/GET), so reloading the page never submits the form twice. A failed POST re-renders with status 400, the message, and your values. | Standard pattern; the right status code for "go and GET this page now". | 302 |
| D46 | 14 | On the Accounts page, account names link to the Journal filtered to that account. The link is added in slice 17, when the Journal exists. | No dead links in between. | Link right away |
| D47 | 15 | Form rows are sent as repeated fields named `account_id`, `debit` and `credit`, without the `[]` suffix from §6.6. Flask reads them with `getlist`. | Flask doesn't need the suffix, and the names stay plain. | `account_id[]` names |
| D48 | 15 | Form messages are written for people ("Fill in Debit or Credit, not both.", "Enter a date as YYYY-MM-DD.") and shown next to the field or line they're about. Balance problems show the library's message at the top (`debits 50.00 ≠ credits 45.00 (difference 5.00)`). | Errors point to exactly what to fix. | Show raw library errors everywhere |
| D49 | 15 | "+ Add line" without JavaScript submits the form and comes back with one more row, all values kept and **no validation shown**. | Adding a row isn't a save, so there's nothing to complain about yet. | Validate on every submit |
| D50 | 15 | Totals and the "Balanced / Difference" line are worked out on the server for every form render, from the amounts that parse, so they're right even without JavaScript. | §6.6 promised the form works without JavaScript; totals are part of that. | JavaScript-only totals |
| D51 | 15 | The **read-only Entry detail page** came in slice 15 rather than 16, because saving redirects to it. Its actions (post, edit, delete, reverse) are slice 16. | You'd otherwise land on a missing page after saving. | A placeholder redirect |
| D52 | 15 | The new-entry date defaults to today. The account dropdown is grouped by type (`<optgroup>`), in the order asset, liability, equity, income, expense. | Fewer keystrokes; with 20 starter accounts, grouping makes the list easy to scan. | Flat alphabetical list |
| D53 | 16 | When an action is refused (post an unbalanced draft, delete or edit a posted entry, reverse twice), the **entry page is shown again with the reason at the top**, using the §6.5 status (400 or 409). There's no redirect, so the message and the entry stay together. | You see the entry and why the action failed in one place. | Redirect with a flash message |
| D54 | 16 | "Delete draft" and "Reverse entry" open a small confirmation panel (HTML `<details>`) before anything happens. It works without JavaScript. | Both need a deliberate second click. A reversal is permanent. | JavaScript `confirm()` pop-ups |
| D55 | 16 | Edit-and-post ("Save & post" on the edit page) saves the edits and posts in **one transaction**. If posting fails (for example, unbalanced), the edits are rolled back too and the form shows the error with your values. | Matches what you asked for: post this version, or change nothing. | Save edits even when posting fails |
| D56 | 16 | The reverse form shows "dated today (YYYY-MM-DD)" and has **no date field**, with a test that checks this. The description is optional; blank means the default "Reversal of #N: ...". | The "always today" rule from §3, visible on the page. | — |
| D57 | 16 | After deleting a draft you land on the Journal (from slice 17; the home page before that). | You're back on the list the draft was in. | Back to the dashboard |
| D58 | 17 | The dashboard compares **assets with liabilities + equity + (income − expenses)**. If they ever differ, it shows a red banner with the difference and asks for a bug report. It can't happen through the app, but the check costs nothing. | The design asked for the check (§6); the failure state is there in case of a bug. | Leave out the failure state |
| D59 | 17 | Account names on the Accounts page and in the Trial balance link to the Journal filtered to that account. The Journal keeps the status tab and the account filter together (e.g. "Drafts" for "Groceries"). | Moves from a total to the entries behind it in one click. | No links |
| D60 | 17 | An empty dashboard suggests the first step: move current balances in by debiting Checking and crediting Opening Balance. | A brand-new ledger otherwise gives no hint where to start. | A bare empty state |
| D61 | 18 | With JavaScript on, **"Save & post" is disabled until debits equal credits** (and are above zero), with a tooltip saying why. "Save draft" always works. The server still checks everything. | Stops a pointless round trip, and the reason is visible. | Leave it enabled and let the server refuse |
| D62 | 18 | The script parses amounts into integer cents with string arithmetic and uses the same amount rules as `parse_amount`. A Node test checks the results match Python's, including that 0.1 + 0.2 = 0.30 exactly. | Keeps the "never floats" rule in the browser too. | `parseFloat` |
| D63 | 18 | How the script behaves on the page (add and remove lines, live totals, clearing the other side, the post button) was checked by running it against the real rendered form in jsdom. jsdom is installed in a scratch folder, not the project, so the project has **no Node dependency**. The repo's tests cover the script's maths (with Node, if installed) and confirm the form works fully without JavaScript. | Real page behaviour verified without adding a JavaScript toolchain to a Python project. | Add Playwright or jsdom to the project |
