# Personal Ledger: Design

A small personal finance tracker on a double-entry ledger: a Python library on SQLite, a `ledger` command-line tool, and a local web app (Flask), tested with pytest.

This document describes **what was built**. The decisions made along the way, and why, are in §7.

| Part | Status |
|---|---|
| Back end (§2–§4) | Built and approved. Branch `main` |
| Command-line tool (§5) | Built and approved. Branch `main` |
| Web app (§6) | Built. Branch `main` |
| Expense tracker (§9) | Built (slices 19–27). Branch `main` |
| Income recording (§10) | Built (slices 28–34). Branch `main` |
| Login (§11) | Built (slices 35–38). Branch `main` |
| Balance sheet (§12) | Built. Branch `main` |
| Tests | 975, all passing (`python -m pytest`) |

---

## 1. Requirements and decisions

**Rules the ledger enforces**
- Five account types: asset, liability, equity, income, expense.
- A journal entry has a header (date, description) and two or more lines.
- Each line has an account and either a debit or a credit amount.
- An entry can only be posted if total debits equal total credits.
- Posted entries are never edited or deleted. Corrections are made with a reversing entry.
- Amounts are integers in the smallest currency unit, never floats.

**Main decisions**

| Topic | Decision |
|---|---|
| Drafts | Entries go `draft → posted`. Drafts can be edited or deleted; posting is guarded by the database. |
| Currency | One currency, 2 decimal places. `12.34` is stored as `1234`. |
| Reversal date | **Always the day the reversal is made** (your computer's local date). Never the original entry's date, and it can't be chosen. |
| Account names | Flat names (e.g. `Groceries`), unique ignoring letter case. |
| Starter accounts | A 20-account personal-finance chart can be seeded on request (§3.1). |
| Interfaces | Library, `ledger` CLI and local web app. All three share one ledger file. |

**Rules are enforced twice.**
1. **In Python**, before any write, with clear messages (`debits 50.00 ≠ credits 45.00 (difference 5.00)`).
2. **In SQLite**, with `CHECK` constraints and triggers, as a backstop. Even raw SQL can't post an unbalanced entry or change a posted one.

The CLI and the web app never write SQL. They call the library, so every rule applies to them too.

### Out of scope

- **Multi-currency.** One currency only. No exchange rates and no per-currency balancing.
- **Tax.** No tax categories, tax calculations or tax reports.
- **Period close.** No closing of months or years, no locked periods and no transfer of income and expenses into equity. Reports compute from all posted entries up to an optional "as of" date.

Also not built: separate books per user (every user sees the same ledger; the login is in §11), renaming or deleting accounts from the interfaces, importing bank statements.

---

## 2. Database schema

File: `src/ledger/schema.sql`. Every statement is `IF NOT EXISTS`, so setting up the schema is safe to repeat.

```sql
-- Every connection runs: PRAGMA foreign_keys = ON  (SQLite leaves it off by default)

CREATE TABLE accounts (
    id          INTEGER PRIMARY KEY,
    name        TEXT    NOT NULL UNIQUE COLLATE NOCASE   -- unique ignoring case (D1)
                CHECK (length(trim(name)) > 0),          -- not blank (D2)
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
    posted_at          TEXT,                                   -- UTC timestamp (D9)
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
| `entry_insert_as_draft` | `BEFORE INSERT` on entries | the new entry isn't a draft, or has `posted_at` set. Every entry starts as a draft, so the post guard always runs (D13) |
| `entry_post_guard` | `BEFORE UPDATE OF status` on entries, draft → posted | fewer than 2 lines, or total debits ≠ total credits |
| `entry_no_update_posted` | `BEFORE UPDATE` on entries | the entry is posted |
| `entry_no_delete_posted` | `BEFORE DELETE` on entries | the entry is posted |
| `line_no_insert_posted` | `BEFORE INSERT` on lines | the parent entry is posted |
| `line_no_update_posted` | `BEFORE UPDATE` on lines | the old **or** new parent entry is posted, so a line can't be moved in or out (D14) |
| `line_no_delete_posted` | `BEFORE DELETE` on lines | the parent entry is posted |
| `account_type_frozen` | `BEFORE UPDATE OF type` on accounts | the account has any lines, even in a draft (D22) |

Trigger messages say what to do instead, e.g. `posted entries cannot be changed; reverse them instead` (D15).

### Why these choices
- **Separate `debit` and `credit` columns** match the rule "either a debit or a credit" exactly, and a `CHECK` can enforce it.
- **`typeof(...) = 'integer'`** stops SQLite's flexible typing from quietly storing `12.5` as a decimal number (D8).
- **`reverses_entry_id UNIQUE`**: an entry can be reversed at most once.
- **`ON DELETE RESTRICT`** on accounts: an account with lines can't be deleted.
- **Account type frozen once used**: changing it would rewrite past reports.

---

## 3. Library

```
src/ledger/
  db.py        DEFAULT_DB = "ledger.sqlite3"         # shared by CLI and web app (D38)
               connect(path) -> Connection            # foreign keys on, autocommit, rows by name
               init_schema(conn)                      # idempotent
               transaction(conn)                      # context manager; nested use joins the outer one
  money.py     parse_amount(text) -> int              # "1,234.56" -> 123456 via Decimal; rejects "1.234"
               format_amount(minor, *, thousands=False) -> str
               is_int_amount / require_int_amount     # ints only; bool and float rejected
  accounts.py  ACCOUNT_TYPES, DEBIT_NORMAL_TYPES
               Account(id, name, type)
               create_account(conn, name, type) -> int
               get_account(conn, id) / get_account_by_name(conn, name)   # name lookup ignores case
               list_accounts(conn, type=None)         # ordered by name
  seed.py      STARTER_ACCOUNTS, seed_chart_of_accounts(conn) -> int created
  entries.py   iso_date(value) -> "YYYY-MM-DD"        # date or strict ISO text (D6)
               Line(account_id, debit=0, credit=0)    # frozen; one positive integer side
               Entry(...), EntrySummary(...), ENTRY_STATUSES
               validate_lines(lines)                  # pure: >= 2 lines, debits == credits
               create_draft(conn, date, description, lines=()) -> id   # any number of lines (D5)
               update_draft(conn, id, date, description, lines)        # replaces header and lines
               delete_draft(conn, id)
               post_entry(conn, id)
               record_entry(conn, date, description, lines) -> id      # draft + post, one transaction
               reverse_entry(conn, id, description=None) -> new id     # dated today, always
               get_entry(conn, id) -> Entry           # header, lines, reversal links both ways
               list_entries(conn, status=None, account_id=None, limit=None)  # newest first (D25)
               count_drafts(conn)
               _today()                               # the one place "today" is read (D16)
  reports.py   normal_balance(type, debit, credit)
               account_balance(conn, account_id, as_of=None) -> int
               balances_by_account(conn, as_of=None) -> [AccountBalance]
               totals_by_type(conn, as_of=None) -> {type: int}
               trial_balance(conn, as_of=None) -> TrialBalance(rows, total_debit, total_credit, is_balanced)
  errors.py    LedgerError
                 ├ InvalidAmountError
                 ├ InvalidAccountError, AccountNotFoundError
                 ├ InvalidEntryError ── UnbalancedEntryError (.debits, .credits)
                 ├ EntryNotFoundError, PostedEntryImmutableError
                 └ EntryNotPostedError, AlreadyReversedError
```

### Rules inside the functions
- **Amounts are integers.** `Line` rejects `float` and `bool` (`True` counts as an `int` in Python). Text is converted with `parse_amount`, never `float()`.
- **Balances use each account's normal side.** Assets and expenses: debits − credits. Liabilities, equity and income: credits − debits.
- **Only posted entries count** in balances and reports. Drafts never do. `as_of` includes entries dated on that day (D21).
- **One query defines "posted, up to as_of"** for every report, so they can't disagree (D24).
- **`reverse_entry`:**
  - The source entry must be posted (else `EntryNotPostedError`) and not already reversed (else `AlreadyReversedError`).
  - It copies every line with debit and credit swapped, links the two entries, and posts the reversal in one transaction.
  - **It is always dated today** and has no date parameter. A test checks the parameter never appears (D18).
  - A blank description becomes `Reversal of #<id>: <original description>`.
  - A reversal can itself be reversed (D17).
- **Every write is all-or-nothing.** `record_entry`, `update_draft`, `reverse_entry` and seeding each run in a single transaction.

### 3.1 Starter chart of accounts

`seed_chart_of_accounts(conn)` creates whichever of these are missing (ignoring case) and returns how many it created. It never changes existing accounts (D3) and only runs when asked (D4).

| Type | Accounts |
|---|---|
| asset | Checking, Savings, Cash |
| liability | Credit Card, Loans |
| equity | Opening Balance |
| income | Salary, Interest, Other Income |
| expense | Rent, Groceries, Utilities, Transport, Dining Out, Health, Insurance, Phone & Internet, Entertainment, Shopping, Other Expenses |

**Opening Balance** is where starting balances go. For example, to record $1,000 already in checking: debit Checking 1,000.00, credit Opening Balance 1,000.00.

---

## 4. How it was built: slices

Each slice was one commit with its own tests, leaving the whole suite passing. Slices 0–1 were built one at a time with a review after each. Slices 2–10 were built in one autonomous session, with every decision logged in §7 and reviewed afterwards. Slices 13–18 were built in one go at your request.

| # | Slice | What it added |
|---|---|---|
| 0 | Scaffold | Project setup, `connect`, `init_schema`, `transaction` |
| 1 | Money | `parse_amount`, `format_amount` |
| 2 | Accounts | Accounts table and functions |
| 3 | Starter chart of accounts | `seed.py` |
| 4 | Draft entries | Entry and line tables, `Line`, `create_draft`, `delete_draft`, `get_entry` |
| 5 | Posting | `validate_lines`, `post_entry`, `record_entry`, insert and post guards |
| 6 | Immutability | The triggers that freeze posted entries |
| 7 | Reversal | `reverse_entry`, including the "dated today, not the original date" test |
| 8 | Reports | `account_balance`, `trial_balance`, frozen account types |
| 9 | Queries for the interfaces | `update_draft`, `list_entries`, `count_drafts`, `balances_by_account`, `totals_by_type` |
| 10 | CLI | `ledger` command (§5) |
| 11 | Property tests | Hypothesis: random ledgers always balance (D37) |
| 12 | Web foundation | App factory, per-request connection, layout, `init-db` |
| 13 | Errors and CSRF | Error pages, Flask-WTF CSRF protection |
| 14 | Accounts page | List with balances, new-account form |
| 15 | Entry form | New entry, save draft, save & post, read-only entry detail |
| 16 | Entry actions | Post, edit, delete and reverse from the entry page |
| 17 | Journal, Dashboard, Trial balance | The remaining pages |
| 18 | Entry form script | Add/remove lines, live totals, exact cents |

Every database rule is tested twice: through the Python API **and** with raw SQL against the triggers and constraints.

---

## 5. Command-line tool

- **`argparse`** from the standard library. Installed as the `ledger` command, also runnable as `python -m ledger` (D36).
- **Which ledger:** `--db PATH`, then the `LEDGER_DB` environment variable, then `ledger.sqlite3` in the current folder.
- Every command except `init` **refuses to run if the ledger file doesn't exist** (D29).
- Accounts are named, ignoring case. Amounts are typed as text (`54.20`, `1,488.75`).
- **Exit codes:** `0` success; `1` a ledger or database error (one line on stderr, no traceback); `2` bad usage.
- On consoles that can't show `≠`, error messages use `!=` (D34).

```
ledger init [--seed]                         create the ledger; --seed adds the starter accounts
ledger accounts list [--type TYPE]           name, type, balance
ledger accounts add NAME TYPE
ledger entry add [--date YYYY-MM-DD] --desc TEXT     date defaults to today (D30)
                 --debit ACCOUNT AMOUNT [--debit ...]
                 --credit ACCOUNT AMOUNT [--credit ...]
                 [--draft]                   posts unless --draft
ledger entry show ID
ledger entry post ID
ledger entry delete ID                       drafts only
ledger entry reverse ID [--desc TEXT]        dated today; there is no --date option
ledger journal [--status draft|posted] [--account NAME] [--limit N]
ledger balance ACCOUNT [--as-of YYYY-MM-DD]
ledger trial-balance [--as-of YYYY-MM-DD] [--all]    --all includes zero balances (D33)
```

```
$ ledger entry add --date 2026-12-12 --desc "Groceries at market" --debit Groceries 54.20 --credit Checking 54.20
Posted entry #18
$ ledger entry add --desc "Oops" --debit Groceries 50 --credit Checking 45
error: debits 50.00 ≠ credits 45.00 (difference 5.00)
```

---

## 6. Web app

### 6.1 Stack

| Part | Choice | Why |
|---|---|---|
| Framework | **Flask 3** | Small and well known, with a built-in test client |
| Pages | **Server-rendered Jinja templates**, plain HTML forms | No build step. Everything works without JavaScript |
| JavaScript | One small script on the entry form (`entry_form.js`) | Add/remove lines and live totals. Convenience only; the server re-checks everything |
| CSRF protection | **Flask-WTF `CSRFProtect`** | Any website open in your browser could otherwise send a form to `127.0.0.1` |
| Access | `127.0.0.1:5000` only, debug off; sign-in required since §11 | Personal; the login keeps others on the same computer out |
| Look | Off-white background, white cards, one teal accent, Inter or the system font, tabular numbers | Calm and readable. Touch targets are at least 44 px. Works at phone width |

### 6.2 Layout

```
src/ledger/web/
  __init__.py      create_app(config=None), CSRFProtect, the init-db command
  __main__.py      python -m ledger.web  ->  127.0.0.1:5000
  db.py            get_conn(): one connection per request, closed at teardown; "No ledger yet" page
  errors.py        library errors -> HTTP status and error page
  forms.py         parse_entry_form(form) -> EntryForm(date, description, rows, lines, errors); typed_totals
  filters.py       money filter (1234567 -> "12,345.67")
  routes/          dashboard.py  accounts.py  entries.py  reports.py   (one Blueprint each)
  templates/       base, index (dashboard), accounts, journal, entry_form, entry_detail,
                   trial_balance, error, ledger_missing, _entry_rows, _status_chip
  static/          app.css, entry_form.js
```

### 6.3 Configuration
- **Ledger file:** the same as the CLI: `LEDGER_DB`, or `ledger.sqlite3` in the current folder (D38). Tests pass `DATABASE` directly.
- **Secret key:** generated on first run and kept next to the ledger file (`ledger.secret_key`), git-ignored (D39).
- **No ledger yet:** every page shows how to create one (HTTP 503). Browsing never creates the file (D40).
- **Create a ledger:** `flask --app ledger.web init-db [--seed]` or `ledger init [--seed]`.

### 6.4 Pages and routes

After a successful form, the app redirects with **303** (POST/Redirect/GET), so reloading never submits twice (D45). A form with problems comes back with status 400, the messages, and everything you typed.

| Method | Route | Does | Success | Refused |
|---|---|---|---|---|
| GET | `/` | Dashboard: totals by type, accounting-equation check, drafts waiting, 5 recent entries | 200 | |
| GET | `/accounts?type=` | Accounts with balances; links to their entries | 200 | 400 bad type |
| POST | `/accounts` | `create_account` | 303 → `/accounts` | 400, form re-shown |
| GET | `/entries?status=&account=` | Journal with All/Drafts/Posted tabs and an account filter | 200 | 400 bad filter |
| GET | `/entries/new` | Entry form (2 lines, date today) | 200 | |
| POST | `/entries` | `action=draft` → `create_draft`; `post` → `record_entry`; `add_line` → form with one more row | 303 → entry | 400, form re-shown |
| GET | `/entries/<id>` | Entry detail with the actions allowed for its state | 200 | 404 |
| GET | `/entries/<id>/edit` | Edit form for a draft | 200 | 404; 409 if posted |
| POST | `/entries/<id>/edit` | `update_draft`, plus `post_entry` for "Save & post", in one transaction (D55) | 303 → entry | 400 form; 409 if posted |
| POST | `/entries/<id>/post` | `post_entry` | 303 → entry | 400 unbalanced, 409 already posted, shown on the entry page |
| POST | `/entries/<id>/delete` | `delete_draft` (after a confirm step) | 303 → Journal | 409 if posted |
| POST | `/entries/<id>/reverse` | `reverse_entry`, dated today; the description is optional | 303 → new entry | 409 if a draft or already reversed |
| GET | `/reports/trial-balance?as_of=&all=1` | Trial balance; zero rows hidden unless `all=1` | 200 | 400 bad date |

**What each entry page offers:**
- **Draft:** Post, Edit, Delete draft.
- **Posted:** Reverse entry only. The form shows "dated today (YYYY-MM-DD)" and has no date field (D56).
- **Reversed:** nothing, just links between the entry and its reversal.

Delete and reverse each need a second click in a small confirmation panel (D54).

### 6.5 Errors

| Error | Status | Shown as |
|---|---|---|
| Bad input: `InvalidAmountError`, `InvalidEntryError`, `UnbalancedEntryError`, `InvalidAccountError` | 400 | The form again, with messages beside the fields (D48), or the entry page with the reason |
| Not allowed: `PostedEntryImmutableError`, `EntryNotPostedError`, `AlreadyReversedError` | 409 | The entry page with the reason at the top (D53) |
| Not found: `EntryNotFoundError`, `AccountNotFoundError`, unknown page | 404 | Error page |
| Database backstop fired (`sqlite3.IntegrityError`) | 409 | Error page; logged as a bug, since Python should have caught it first |
| Missing or expired CSRF token | 400 | "Form expired: reload and try again" (D43) |

### 6.6 Entry form
- Lines are sent as repeated `account_id`, `debit` and `credit` fields (D47).
- `parse_entry_form` is a pure function:
  - blank rows are ignored but kept for re-display
  - amounts go through `parse_amount`
  - each row needs an account and exactly one amount above zero
  - the date must be `YYYY-MM-DD`
- "Save draft" needs at least one valid line and may be unbalanced. "Save & post" needs a balanced entry with at least two lines.
- **Without JavaScript:** totals and "Balanced / Difference" are worked out on the server (D50), and "+ Add line" reloads the form with an extra row and no validation (D49).
- **With JavaScript:**
  - lines are added and removed in place, never below two
  - totals update as you type
  - typing in Debit clears Credit on that line, and the other way round
  - "Save & post" stays disabled until the entry balances (D61)
  - amounts are parsed to integer cents with string arithmetic, never floating point (D62)

### 6.7 Testing

| Area | How |
|---|---|
| Library | pytest with an in-memory SQLite database; every rule tested through Python and raw SQL |
| Property tests | Hypothesis builds 150 random ledgers per run and checks they always balance |
| CLI | `main([...])` against a temporary ledger file, with output captured |
| Forms | `parse_entry_form` unit tests |
| Web | Flask test client against a temporary ledger file: status codes, redirects, messages, and the database after every POST. Immutability through HTTP: edit or delete of a posted entry returns 409 and changes nothing |
| CSRF | Tests run with CSRF off, except dedicated tests that check a missing token is refused and a valid one accepted |
| JavaScript | A Node test checks the script's amount maths matches Python's (skipped if Node isn't installed). Page behaviour was checked once against the real rendered form in jsdom, outside the project (D63) |

There's no automated browser testing. Clicking through in a real browser is the final manual check.

---

## 7. Decision log

Decisions made while building, beyond what the original design specified. **D1–D36 were reviewed and approved on 2026-12-13.** D37–D63 cover the property tests and the web app.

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

---

## 8. Open items

- **Click through in a real browser.** Automated tests cover the server side and the script's maths; the in-page behaviour was checked in jsdom, not a real browser (D63).
- **Login hardening** (not planned, D106): no lockout or rate limit after failed sign-ins, no password change or user removal from the CLI yet.
- **Possible later additions** (not planned): renaming accounts from the interfaces (D23), CSV export, importing bank statements.

---

## 9. Expense tracker (extension)

A quick way to record day-to-day spending, built **on top of** the ledger. It adds no new accounting rules and changes none: the core files (`schema.sql`, `db.py`, `money.py`, `accounts.py`, `entries.py`, `reports.py`, `errors.py`) are untouched. Every expense is an ordinary posted entry made by `record_entry`, so it's balanced and immutable, and corrections still go through `reverse_entry`.

### 9.1 What an expense is

"Spent ₹500 on dinner from Checking" becomes one posted entry with two lines:

| Account | Debit | Credit |
|---|---:|---:|
| Dining Out (expense) | 500.00 | |
| Checking (asset) or Credit Card (liability) | | 500.00 |

### 9.2 New tables

They live in their own file, `src/ledger/expenses/schema.sql`. They're created by `ledger init`, `init-db`, and on the web app's first request, so an existing ledger picks them up.

```sql
keyword_rules (
  id          INTEGER PRIMARY KEY,
  keyword     TEXT NOT NULL UNIQUE COLLATE NOCASE   -- canonical: lowercase a-z 0-9, single spaces
              CHECK (keyword <> '' AND keyword NOT GLOB '*[^a-z0-9 ]*' AND ...),
  account_id  INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
  created_at  TEXT NOT NULL DEFAULT (datetime('now'))
)
expense_settings (
  id                    INTEGER PRIMARY KEY CHECK (id = 1),       -- exactly one row
  default_paid_from_id  INTEGER REFERENCES accounts(id) ON DELETE SET NULL
)
```

Triggers: a rule's account must be an **expense** account, and the default "paid from" must be an **asset or liability**. An account used by a rule or the setting can't change to a type that breaks this. As with the core, Python checks first and gives a clear message; the triggers are the backstop.

### 9.3 Library (`src/ledger/expenses/`, plus `src/ledger/inr.py`)

| Module | Functions |
|---|---|
| `inr.py` | `parse_inr_amount(text)` accepts `₹`, Indian grouping (`1,00,000`) and Western grouping (`100,000`), then hands off to `parse_amount`. `format_inr(minor)` gives `₹1,00,000.00`. |
| `rules.py` | `canonical_keyword`, `add_rule`, `delete_rule`, `list_rules`, `rules_map`, `STARTER_RULES`, `seed_keyword_rules` |
| `settings.py` | `get_default_paid_from`, `set_default_paid_from`, `paid_from_accounts`, `seed_default_paid_from` |
| `vocab.py` | The parser's words: payment words, date words, currency and filler words; `canonical_words` |
| `quickadd.py` | `parse_quick_add(text, *, today, rules, payment_accounts, default_paid_from)` is the **pure** parser; `match_keyword` exposes the longest-match rule. `payment_accounts`, `load_context`, `parse_for` and `record_expense` are the database wrappers. |
| `spending.py` | `parse_month`, `shift_month`, `month_label`, `percent_change`, `monthly_summary(conn, month)`, `spending_history(conn, end_month, months=12)` |
| `errors.py` | `InvalidRuleError`, `RuleNotFoundError`, `InvalidSettingError`, `QuickAddError`, `InvalidMonthError`, all `LedgerError`s |

The web layer adds `web/charts.py`: pure SVG bar-chart geometry (`bar_chart`, `nice_step`, `short_rupees`).

### 9.4 Keyword rules

- **Matching is on whole words, ignoring case.** Text is split into words, and each word is reduced to `a-z0-9` (so `Domino's` becomes `dominos`). A keyword matches when its words appear next to each other in the sentence. So `tea` doesn't match `team`.
- **Longest keyword wins**, measured in characters. Ties go to the keyword that appears first in the sentence. So `swiggy instamart` (Groceries) beats `swiggy` (Dining Out), and `amazon fresh` beats `amazon`.
- A keyword needs at least one letter. It can't be only payment, date or filler words (`cash`, `yesterday`, `on`): those mean something else to the parser.
- **Starter rules** cover the 11 starter expense accounts, with common Indian merchants: Swiggy, Zomato, Blinkit, Zepto, BigBasket, DMart, Uber, Ola, Rapido, IRCTC, Jio, Airtel, Amazon, Flipkart, Myntra, BookMyShow, PVR, Apollo, PharmEasy, LIC and others. Seeding follows D3: it's idempotent, and it skips keywords that already exist and accounts that are missing.
- **Rules page** (`/rules`): list rules grouped by account, add a rule, delete a rule, and "Add starter rules".

### 9.5 Settings

The **Settings page** (`/settings`) chooses the default "paid from" account from the asset and liability accounts. `ledger init --seed` sets it to Checking if nothing is set yet. With no default and no payment word, quick add asks.

### 9.6 Quick-add parser

`parse_quick_add` is a pure function: no database access, no clock, no AI. It takes the sentence and everything it needs as arguments and returns a `ParsedExpense` (amount, entry date, description, expense account or none, paid-from account or none, the matched keyword, and a suggested keyword). It raises `QuickAddError` for anything it can't resolve.

The steps, in order:

1. **Category:** the longest keyword match.
2. **Paid from:** the payment words. `cash` → Cash; `card`, `credit card`, `cc` → Credit Card; `upi`, `gpay`, `phonepe`, `bank`, `debit card`, `netbanking` → Checking. Longest match first, and these override the default. Two words naming different accounts is an error. So is a payment word whose account doesn't exist.
3. **Date:**
   - `today` and `yesterday`
   - `day before yesterday`
   - weekday names (`monday`, `last monday`, `mon`): the most recent such day *before* today
   - `YYYY-MM-DD` and day-first `DD/MM` or `DD/MM/YYYY`

   The default is today. Two dates, or a date after today, is an error.
4. **Amount:** exactly one number, with an optional `₹`/`rs`/`inr` before it or `/-`/`rs` after it, using Indian or Western grouping and up to 2 decimals. More than zero. No amount, or two amounts, is an error.
5. **Description:** the words left over, after removing the amount, currency, date and payment words, and then trimming filler words (`spent`, `paid`, `on`, `for`, `at`, ...) from both ends. So `spent 500 on dinner` becomes "Dinner", and `lunch at swiggy 450 card` becomes "Lunch at swiggy". If nothing is left, the category name is used instead.

| Input | Amount | Category | Paid from | Date |
|---|---|---|---|---|
| `spent 500 on dinner` | 500.00 | Dining Out | default | today |
| `uber 230 cash` | 230.00 | Transport | Cash | today |
| `1,200 groceries yesterday` | 1,200.00 | Groceries | default | yesterday |
| `₹1,00,000 rent 01/12` | 1,00,000.00 | Rent | default | 1 Dec |
| `300 haircut` | 300.00 | none: ask | default | today |

### 9.7 Quick add on the dashboard

`POST /quick-add`:

- **A keyword matched, and paid-from is known:** post via `record_expense`, which builds the two lines and calls `record_entry`. The app redirects to `/?posted=<id>`, and the dashboard shows a "Posted" card: amount, category ← paid from, date, description, with a **one-click Reverse** button (`POST /quick-add/<id>/reverse`, which calls `reverse_entry`, dated today as always, then returns to the dashboard with a message).
- **No keyword matched** (or no paid-from): post nothing. Show the parsed amount, date and description, and ask for the category (and paid-from if needed). A "Remember" box, ticked by default, holds the suggested keyword (the leftover words, editable). `POST /quick-add/confirm` saves the rule **and** posts the entry in one transaction.
- **The parser failed:** show the message under the box, with your text kept (400).

### 9.8 Spending reports

- **Spend** for an expense account over a period is the sum of `debit − credit` on **posted** lines in that period. Drafts never count. Credits (refunds, reversals) reduce spend, and a reversal counts in the month it's dated, which is the day it was made.
- **Monthly summary** (`/spending?month=YYYY-MM`, default this month): spend per expense account, the total, and the change against the previous month (amount and %, with no % when last month was zero). Previous/next month links.
- **History** (`/spending/history`): the last 12 months up to this month. A table of monthly totals, an inline SVG bar chart drawn on the server (no JavaScript, no chart library), and a per-category breakdown table (categories × months).

### 9.9 Money display and parsing

- **Display:** every amount in the web app shows as `₹` with Indian grouping: `₹1,00,000.00`, `-₹500.00`. The CLI keeps plain `1,00,000.00`-style numbers without the symbol, because Windows consoles can't always print `₹` (same reason as D34).
- **Parsing:** the entry form, the CLI and quick add all accept `1,00,000`, `100,000`, `100000` and an optional leading `₹`, through `parse_inr_amount`. The entry-form script does the same, still in integer paise.

### 9.10 Navigation

Dashboard · Spending · History · Rules · Settings · **Books ▾** (Accounts, Journal, Trial balance) · New entry. The dashboard now shows quick add, this month's spend (total, change against last month, top five categories) and recent entries, plus the drafts banner when there are drafts. The totals by account type and the "books balance" check (D58) moved to **Books › Accounts**. The Books menu is an HTML `<details>` dropdown, so it needs no JavaScript.

### 9.11 Slices

Each slice is one commit with its own tests, and the full suite passed after every one. Built in one session at your request.

| # | Slice |
|---|---|
| 19 | Rupee display and Indian digit grouping (`inr.py`, filter, entry form, CLI, script) |
| 20 | Keyword rules: table, functions, starter rules |
| 21 | Rules page |
| 22 | Settings: table, functions, page |
| 23 | Quick-add parser (pure, unit tested) |
| 24 | Quick add on the dashboard: post, one-click reverse, unknown-category flow |
| 25 | Monthly summary |
| 26 | History with the SVG chart |
| 27 | Navigation: Books menu, new dashboard |

### 9.12 Decisions

| # | Slice | Decision | Why | Alternative not taken |
|---|---|---|---|---|
| D64 | all | **The core files are untouched** (`schema.sql`, `db.py`, `money.py`, `accounts.py`, `entries.py`, `reports.py`, `errors.py`, `seed.py`; `git diff` since the design commit is empty). The tracker's tables and triggers live in `expenses/schema.sql`. | You asked not to change the core or weaken any rule. Adding beside it makes that easy to check. | Add the tables to `schema.sql` |
| D65 | 19 | Indian grouping is parsed by a new `parse_inr_amount`, which normalises `1,00,000` and a leading `₹` and then calls the unchanged `parse_amount`. Badly grouped text (`1,00,00`) is rejected. | Keeps D64, and the core's amount rules still decide. | Change `parse_amount` |
| D66 | 19 | The web shows `₹` **with Indian grouping** (`₹1,00,000.00`). The CLI shows Indian grouping **without** `₹`. | The rupee sign and lakh grouping go together. Windows consoles can't always print `₹` (same as D34). | Western grouping with `₹` |
| D67 | 19 | The entry-form script keeps the rupee sign as `\u20B9`, so the file stays plain ASCII. Its Node test now also compares every case with Python's answer. | No encoding surprises; the browser and the server can't drift apart. | A literal `₹` |
| D68 | 20 | Keywords are stored in **canonical form**: lowercase `a-z0-9` words joined by single spaces. `Domino's` becomes `dominos`, and `D-Mart` becomes `dmart`. A database `CHECK` enforces the form. | Uniqueness and matching then mean the same thing. | Store as typed and normalise on every match |
| D69 | 20 | A keyword can't be **only** parser words (`cash`, `yesterday`, `on`). It may contain one (`sunday market`). | Otherwise a rule could silently hijack a payment or date word. | No check |
| D70 | 20 | Rules point at **expense accounts only**, and the default paid-from at **asset or liability** accounts: checked in Python, with triggers as the backstop. A trigger on `accounts` also stops such an account from changing to a type that breaks this. | Same "enforce twice" principle as the core. An expense can't be "paid from" Groceries. | Python only |
| D71 | 20 | 157 starter rules across the 11 starter expense accounts. Seeding follows D3: it's idempotent, never changes your rules, and skips missing or non-expense accounts. `ledger init --seed` and `init-db --seed` add them, and the Rules page has an "Add starter rules" button for ledgers created earlier. | Your existing ledger gets them in one click, without re-running init. | Seed automatically on first run (D4 says no) |
| D72 | 21 | The web app adds the tracker's tables to an existing ledger **on its first request** (`CREATE ... IF NOT EXISTS`, once per app). It still never creates the ledger file itself (D40). | Your current ledger works after an upgrade, with no extra command. | A migration command |
| D73 | 22 | `ledger init --seed` sets the default paid-from to **Checking** if nothing is set yet. With no default and no payment word, quick add asks. | Most Indian day-to-day spend is UPI from a bank account. | Cash |
| D74 | 23 | Payment words map to the **starter account names**: cash → Cash; card, credit card, cc → Credit Card; upi, gpay, phonepe, bank, netbanking, debit card → Checking. If the named account is missing, quick add says so rather than guessing. | Simple and predictable. Making payment words editable would be a second rules table. | A payment-word rules table |
| D75 | 23 | Order: keyword, then payment word, then date, then amount. Keyword words **stay in the description**; payment, date and currency words don't. Filler words are trimmed only at the ends, so "Lunch at swiggy" keeps its "at". | Good descriptions with no extra typing. | Remove filler words everywhere |
| D76 | 23 | **Longest keyword wins**, by characters; ties go to the one earliest in the sentence. Matching is on whole words, so `tea` never matches `team`. | What you specified, made deterministic. | Most words, or first match |
| D77 | 23 | Weekday names mean the most recent such day **before** today ("monday" on a Monday is last week). `DD/MM` is day first, and without a year it's the most recent such date that isn't in the future. Future dates and two dates are errors. | Indian date order; "today" covers today. | Allow future dates |
| D78 | 23 | Exactly one amount. "dinner 500 tea 20" is an error, not a sum or a guess. A token that looks like a number but isn't valid (`1,00,00`) is an error, not a description word. | A wrong amount posted silently is worse than being asked. | Take the first or largest number |
| D79 | 23 | When nothing matches, the **suggested keyword is all the leftover words** (`spent 900 on hair cut at salon` gives `hair cut at salon`), shown in an editable box, with "Remember" ticked. | You see exactly what will be saved, and can shorten it to one word. | First word only |
| D80 | 24 | Confirming an unknown category **saves the rule and posts the entry in one transaction**. A bad keyword (for example, a duplicate) posts nothing, and the panel shows why. The confirm panel also lets you correct the amount, date, description and paid-from. | Matches "post this, and remember it" as one action. | Post first, then try the rule |
| D81 | 24 | The one-click Reverse on the "Posted" card has **no confirmation step**, unlike the entry page (D54). The card stays clickable through `/?posted=<id>`, and it shows "Reversed" once done. | You asked for one click; a reversal is itself a visible, reversible entry. | Reuse the `<details>` confirmation |
| D82 | 25 | Spend is `debit − credit` on posted lines in expense accounts, so refunds and reversals reduce it, and a month can be negative. A reversal counts in **the month it's dated** (today), so past months never change. | What you specified ("net of credits"), and it follows the core's reversal rule. | Exclude reversed entries from their original month |
| D83 | 25 | Change against last month shows the amount and a whole-number %. There's no % when last month was zero or negative. Up is red, down is green, with ▲/▼ arrows, so colour isn't the only signal. | A % of nothing is meaningless. For spending, up is usually the bad direction. | Always show % |
| D84 | 26 | The chart is drawn on the server: one series, one colour (the app's accent), thin bars with rounded tops on a zero baseline, recessive grid, axis labels in Indian units (₹40k, ₹1.5L). Only the latest month gets a direct value label. Native SVG `<title>` tooltips give hover without JavaScript, and each bar links to that month. The table below is the accessible view. | Follows the data-viz guidance; no chart library, no JavaScript, as asked. | A JavaScript chart library |
| D85 | 26 | History ends at this month by default, with Earlier/Later links in 12-month steps. The category table lists categories × months, with totals. | Matches "last 12 months"; you can still look further back. | A date-range picker |
| D86 | 27 | The dashboard's type totals and "books balance" check (D58) **moved to Books › Accounts** rather than being dropped. The drafts banner stays on the dashboard. | The dashboard is now about spending; the accounting check is still one click away. | Remove them |


---

## 10. Income recording (extension)

Quick add records money **coming in** as well as going out. As in §9, nothing in the core changes: the core files (including `seed.py`) are untouched, and every income entry is an ordinary posted entry made by `record_entry`.

### 10.1 What an income entry is

"Got ₹5,000 gift from uncle in cash" becomes one posted entry:

| Account | Debit | Credit |
|---|---:|---:|
| Cash (asset): the "received into" account | 5,000.00 | |
| Gifts Received (income) | | 5,000.00 |

### 10.2 Accounts

Two more starter accounts: **Gifts Received** (income) and **Gift Card** (asset). They're added by `expenses.starter.seed_tracker_accounts`, which calls the core's `create_account`. It's idempotent and skips names that already exist, like D3. `ledger init --seed`, `init-db --seed` and the Rules page's "Add starter rules" button all run it, so an existing ledger gets them in one click.

### 10.3 Keyword rules

A rule may now point at an **income** account as well as an expense account. The triggers are replaced to allow both (they're dropped and recreated, so existing ledgers pick up the change). An account used by a rule must stay an expense or income account. New starter rules:

- salary, payroll, bonus, stipend → Salary
- gift, gifted, shagun → Gifts Received ("gift" moves from Other Expenses)
- interest, fd interest → Interest
- cashback, dividend → Other Income

The Rules page groups income rules separately, and its category list has an Expenses group and an Income group.

### 10.4 Settings

A default **"received into"** account, separate from "paid from". It must be an **asset** account (Python check plus trigger). It's stored in its own one-row table, `income_settings`, so no existing table is altered. `init --seed` sets it to Checking if nothing is set yet.

### 10.5 Quick add

- The parser takes the income account ids as well as the rules. If the winning keyword points at an income account, the result is **income**: debit the received-into account, credit the income account (`record_income`, through `record_entry`).
- **Money words** pick the account for either direction. New ones: `savings` → Savings and `gift card` → Gift Card. Income needs an asset account, so `card` (Credit Card) can't receive income, and quick add says so. `gift card` also works as a paid-from source for expenses.
- New filler words, trimmed from the ends of the description: got, received, credited, earned, into.
- **A keyword inside a money phrase** (`gift` in `gift card`) is used only when no other keyword matches. So `dinner 600 gift card` is Dining Out paid from Gift Card, and `gift card 2,000 from Priya` is Gifts Received into Gift Card. In that case the phrase stays in the description.

| Input | Kind | Amount | Category | Account | Description |
|---|---|---|---|---|---|
| `salary 85,000` | income | 85,000.00 | Salary | default received-into | Salary |
| `got 5,000 gift from uncle in cash` | income | 5,000.00 | Gifts Received | Cash | Gift from uncle |
| `gift card 2,000 from Priya` | income | 2,000.00 | Gifts Received | Gift Card | Gift card from Priya |
| `dinner 600 gift card` | expense | 600.00 | Dining Out | Gift Card | Dinner |

- **Posted card:** the same as for expenses, labelled income or expense, with the one-click Reverse.
- **No keyword:** nothing is posted. The panel first asks **"Income or expense?"** (two buttons, no JavaScript), then the category of that kind and the paid-from or received-into account. "Remember" saves the word as a rule, in the same transaction as the entry.

### 10.6 Reports

- **Income** for an income account is `credit − debit` on posted lines, the mirror of spend (§9.8).
- **Monthly summary:** the three figures (income, spent, net) at the top, then **one statement table** with one header row: an Income section with its total, a Spending section with its total, and Net (income − spend) as the last row. Each row shows this month, last month and the change.
- **History:** each month shows income beside spend. The chart has two bars per month (income and spend, two colours, with a legend), and the table gains Income and Net rows.

### 10.7 Slices

Each slice is one commit with its own tests, and the full suite passed after every one. The core files are still untouched (`git diff` since the §9 design commit is empty).

| # | Slice |
|---|---|
| 28 | Starter accounts: Gifts Received, Gift Card |
| 29 | Income keyword rules: triggers, starter rules, Rules page |
| 30 | Received-into setting: table, functions, Settings page |
| 31 | Parser: income, money words, keyword inside a money phrase; `record_income` |
| 32 | Quick add on the dashboard: income posting, "income or expense?" flow |
| 33 | Monthly summary: income, net |
| 34 | History: income beside spend |

### 10.8 Decisions

| # | Slice | Decision | Why | Alternative not taken |
|---|---|---|---|---|
| D87 | 28 | Gifts Received and Gift Card are created by `expenses.starter`, not added to `seed.STARTER_ACCOUNTS`. `init --seed` reports them on their own line. | `seed.py` is a core file (D64). | Edit the core starter chart |
| D88 | 28 | The Rules page's **"Add starter rules" also creates those two accounts** if they're missing, and says so. | Your existing ledger gets the gift rules in one click; otherwise they'd be skipped for lack of an account. | A separate "add accounts" button |
| D89 | 29 | The old expense-only rule triggers are **dropped and recreated** under new names by `init_expense_schema`, which already runs on the web app's first request and on `ledger init`. The type-freeze trigger is recreated the same way. | `CREATE TRIGGER IF NOT EXISTS` alone would leave existing ledgers on the old rule. | A migration command |
| D90 | 29 | Starter income rules are kept in their own table (`STARTER_INCOME_RULES`), and seeding only uses an account **of the expected type**. A "Rent" income account doesn't get the rent expense keywords, and an expense "Salary" doesn't get the salary keywords. | Rules can now point at either type, so the name alone isn't enough. | Match by name only |
| D91 | 29 | "gift" moved from Other Expenses to Gifts Received. Seeding never changes your rules (D71), so a ledger that already has `gift` → Other Expenses keeps it until you delete it on the Rules page. | Receiving a gift is the common quick-add case; giving one can be a rule of your own (e.g. "gift for"). | Keep "gift" as an expense |
| D92 | 30 | The received-into default lives in a **new one-row table**, `income_settings`, not a new column on `expense_settings`. | Every statement stays idempotent SQL: SQLite has no `ADD COLUMN IF NOT EXISTS`. | `ALTER TABLE` with a Python check |
| D93 | 30 | Both defaults are on **one form with one Save**. A field missing from the post leaves that setting alone, and if either is invalid, neither is saved. | One page, one action; no half-saved settings. | Two forms |
| D94 | 31 | Money words (cash, savings, gift card, upi, ...) serve **both directions**. For income, `card`/`credit card`/`cc` is an error, not a fallback to the default. | One vocabulary to learn. A liability can't receive income, and guessing another account would post somewhere you didn't say. | Separate income words |
| D95 | 31 | A keyword lying **strictly inside** a longer money phrase ("gift" in "gift card") ranks below every other keyword. A keyword that *contains* a money word ("bank charges") still wins as before. | "tea 50 gift card" must be Dining Out paid by gift card, while "gift card 2,000 from Priya" has no other keyword and is a gift. | Longest keyword always wins |
| D96 | 31 | `parse_quick_add` gained keyword arguments with defaults (`income_accounts`, `receipt_accounts`, `default_received_into`) and still returns `ParsedExpense`, now with `kind`. Without `income_accounts`, every rule is an expense, exactly as in §9. | The §9 callers and the 98 parser tests keep working unchanged. | A new parser function |
| D97 | 32 | With no keyword, the "income or expense?" question is two submit buttons that re-send the sentence with `kind`. Nothing is stored between the steps. If a keyword matches, it decides the kind. | No JavaScript and no server-side state; the sentence is the state. | Radio buttons on the confirm panel |
| D98 | 33 | The monthly page is now "Monthly summary" (nav: **Summary**), and the history page is "History". The URLs are unchanged. For income and net, **up is green** (`good_up`); spend keeps up-is-red (D83). | The pages show more than spending now; colour follows meaning. | Keep "Spending" |
| D99 | 34 | The history chart uses categorical slots 1 and 2 of the dataviz reference palette (blue `#2a78d6` income, orange `#eb6834` spend), checked with its validator. The app's accent failed its chroma check as a series colour. The legend names both series and shows the latest month's values; the old single value label is gone because two labels would collide. | Two series need two distinguishable colours and a legend. | Accent plus a tint |
| D100 | fix | With no received-into setting, quick add uses the **paid-from default if it's an asset** (e.g. Bank), via `effective_received_into`. A credit-card default is never used for income. Settings shows this as "Same as paid from (Bank)". | Ledgers made before income existed have only a paid-from default, so an income rule like `cut` → Interest asked for an account every time instead of posting. | Ask every time until the setting is chosen |
| D109 | change | The monthly summary's separate Spending and Income cards became **one statement**: Income, Total income, Spending, Total spending, then Net. A section with nothing in it says so in a row, and its total still shows ₹0.00. | Reads like an income statement, top to bottom, with one set of column headings. | Two tables |

## 11. Login (extension)

The web app asks you to sign in. As in §9 and §10, the core files are untouched: the users table and its code live in a new package, `src/ledger/auth/`.

### 11.1 Users table

| Column | Type | Rule |
|---|---|---|
| `id` | INTEGER PRIMARY KEY | |
| `username` | TEXT NOT NULL UNIQUE **COLLATE NOCASE** | 1–64 characters: letters, digits, `.` `_` `-` `@`. A name in capitals and the same name in lower case are one user |
| `password_hash` | TEXT NOT NULL | Only a salted hash from `werkzeug.security.generate_password_hash` (scrypt by default). A `CHECK` requires the `method$salt$hash` shape as a backstop |
| `created_at` | TEXT NOT NULL | UTC timestamp, set by the database |

The plain password is never stored, logged, printed or put in the session.

### 11.2 Library (`src/ledger/auth/`)

| Function | Does |
|---|---|
| `init_auth_schema(conn)` | Creates the table. Safe to run again; `ledger init` and the web app's first request run it |
| `create_user(conn, username, password)` | Checks the username and password (at least 8 characters), hashes, inserts. A duplicate name, in any case, is refused |
| `authenticate(conn, username, password)` | Returns the `User`, or `None`. An unknown name still runs one hash check, so both failures take about as long |
| `get_user(conn, id)`, `count_users(conn)` | Lookups for the session and the login page |

### 11.3 Adding a user

`ledger user add USERNAME` asks for the password twice with `getpass` (nothing is echoed). It refuses a mismatch, a short password or a name that's taken. There is no sign-up page and no default user, so no username or password appears in the code, seed data, tests or docs. Tests make up random passwords at run time.

### 11.4 Web

- **`/login`** (GET, POST): header "Aspire Personal Finance", username, password and a Sign in button, in the existing card and form styles. The form keeps its CSRF token.
- **Wrong name or wrong password:** the same message, "Incorrect username or password.", with HTTP 401. The username you typed is kept; the password isn't.
- **Every other page** needs a signed-in session. Without one, it redirects (302) to `/login?next=<the page>`. After signing in you go back there; `next` is only followed if it's a path on this site. Static files (the stylesheet) are open.
- **Session:** on sign-in it's cleared and then holds only the user id. Each request checks that user still exists. The cookie is `HttpOnly` and `SameSite=Lax`, signed with the existing git-ignored secret key file, and ends when the browser closes.
- **Sign out:** a link-styled button in the navigation, sent as a POST with the CSRF token, so another site can't sign you out. It clears the session and goes to `/login`.
- **No users yet:** the login page says to run `ledger user add USERNAME`.

### 11.5 Slices

Each slice is one commit with its own tests, and the full suite passed after every one. The core files are untouched.

| # | Slice |
|---|---|
| 35 | Users table and `ledger.auth` library |
| 36 | `ledger user add USERNAME` |
| 37 | Login page, session and sign-out route |
| 38 | Every page requires sign-in; sign-out link in the navigation |

### 11.6 Decisions

| # | Slice | Decision | Why | Alternative not taken |
|---|---|---|---|---|
| D101 | 35 | Users live in the ledger file, in a new `ledger.auth` package with its own `schema.sql`. | One file to back up; the core stays untouched (D64). | A separate users database |
| D102 | 35 | Case-insensitive uniqueness by `COLLATE NOCASE`, and the name is stored as typed (trimmed). | You can sign in whatever the capitals, and two users can't differ only by case. | Lowercase every name |
| D103 | 35 | Passwords need at least 8 characters, nothing more. | A local app; a length floor stops accidents without rules that push people to write passwords down. | Character-class rules |
| D104 | 37 | One generic failure message, and a hash check even for unknown names. | Neither the message nor the timing says which part was wrong. | "No such user" |
| D105 | 37 | Sign-out is a POST with CSRF, styled as a link. | A GET sign-out could be triggered by any page you visit. | A plain link |
| D106 | 37 | No lockout or rate limit. | The app listens only on `127.0.0.1`; anyone who can reach it is already on your computer. Listed in §8. | Lock after N failures |
| D107 | 38 | The check is one `before_request` hook for the whole app, with a short allow-list (`/login`, static files). | A new page is protected by default; nothing to forget. | A decorator on each route |
| D108 | 38 | Web tests sign in by setting the session's user id on a real user with a random password; the login tests use the real form. | The 845 existing tests keep testing their pages, not the login. | A setting that turns login off |

## 12. Balance sheet

**Books › Balance sheet** (`GET /reports/balance-sheet?as_of=&all=`) shows what you own and owe on a date. It's read-only and built on the existing `reports.balances_by_account`; the core files are untouched.

### 12.1 What it shows

| Part | Value |
|---|---|
| **Assets** | Each asset account's balance (debit-normal), then **Total assets** |
| **Liabilities** | Each liability account's balance (credit-normal), then **Total liabilities** |
| **Equity** | Each equity account's balance, then **Earnings to date**, then **Total equity** |
| Earnings to date | All posted income − all posted expenses, dated on or before the as-of date. **Computed, never posted**: no closing entry |
| **Net worth** | Total assets − total liabilities (a card at the top) |
| Check | "✓ Assets equal liabilities plus equity", with the three figures; a red alert if they ever differ |

The **as-of** date defaults to today. Only posted entries count, so drafts never do, and a reversal counts on its own date (D82). Accounts with a zero balance are hidden unless you tick "Show zero balances", as on the trial balance. A bad date gives the usual 400 page.

### 12.2 Library

`ledger.balance_sheet.balance_sheet(conn, as_of=None) -> BalanceSheet`, with `assets`, `liabilities`, `equity` (tuples of `AccountBalance`), `total_assets`, `total_liabilities`, `earnings_to_date`, `total_equity`, and the properties `net_worth`, `liabilities_and_equity`, `difference` and `is_balanced`.

### 12.3 Decisions

| # | Decision | Why | Alternative not taken |
|---|---|---|---|
| D110 | A new module, `ledger/balance_sheet.py`, instead of a function in `reports.py`. | Keeps the core files untouched (D64), and it only reads `balances_by_account`. | Add to `reports.py` |
| D111 | Earnings to date is a **computed line under Equity**, from the same posted totals. Nothing is posted and no period is closed. | You asked for no closing entry; it's also what makes the sheet balance before any year-end close (§1, out of scope). | A closing entry into a Retained Earnings account |
| D112 | Net worth is shown as its own figure even though it always equals total equity. | It's the number most people look for; the footnote says the two are the same. | Show only total equity |
| D113 | The check is computed (`difference`), not assumed. If it ever fails, the page says by how much and calls it a bug, like the books check on Accounts (D58). | The database already guarantees balanced entries, so a failure would mean a real fault. | No check |
| D114 | Its look reuses the summary's statement table (section headings, total rows, a final row in the footer). | One visual language for statements. | A new layout |
