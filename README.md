# Personal Ledger

A small personal finance tracker built on a double-entry ledger, where every transaction is recorded as equal debits and credits across your accounts. It's a Python library on SQLite, with a `ledger` command-line tool and a local web app on top, all sharing one ledger file on your computer. The web app is also a quick expense and income tracker in rupees: type "uber 230 cash" or "salary 85,000" and it's posted.

## The accounting rules it enforces

Each rule is checked **in Python** before anything is written, with a clear message. Most are checked again **in the database** (SQLite `CHECK` constraints and triggers) as a backstop, so even raw SQL typed into the database can't break them. The command-line tool and the web app never write SQL; they go through the library, so the rules apply to them too.

| Rule | Python | Database | Where |
|---|:---:|:---:|---|
| Every account is one of five types: asset, liability, equity, income, expense | ✓ | ✓ | `accounts.create_account`; `CHECK (type IN (...))` |
| Account names are unique (ignoring case) and not blank | ✓ | ✓ | `accounts.create_account`; `UNIQUE COLLATE NOCASE`, `CHECK` |
| An entry has a date and a description | ✓ | ✓ | `entries.iso_date`, `_clean_description`; `CHECK (date(entry_date) IS entry_date)`, `CHECK (length(trim(description)) > 0)` |
| Each line has an account and **either** a debit **or** a credit, above zero | ✓ | ✓ | `entries.Line`; `CHECK ((debit > 0 AND credit = 0) OR (debit = 0 AND credit > 0))`, foreign key to `accounts` |
| Amounts are whole numbers of cents, never floats | ✓ | ✓ | `money.parse_amount`, `Line`; `CHECK (typeof(debit) = 'integer')` |
| An entry can be posted only with **two or more lines** and **total debits = total credits** | ✓ | ✓ | `entries.validate_lines`, `post_entry`; triggers `entry_post_guard`, `entry_insert_as_draft` |
| Posted entries are never edited or deleted, lines included | ✓ | ✓ | `entries.update_draft`, `delete_draft`; triggers `entry_no_update_posted`, `entry_no_delete_posted`, `line_no_insert/update/delete_posted` |
| Corrections are made by a reversing entry, and an entry can be reversed only once | ✓ | ✓ | `entries.reverse_entry`; `UNIQUE (reverses_entry_id)` |
| A reversal is dated the day it's made, not the original entry's date | ✓ | | `entries.reverse_entry` (it has no date parameter; a test checks this) |
| Only posted entries count toward balances and reports | ✓ | | `reports` (one shared query) |
| An account's type can't change once it's used | | ✓ | trigger `account_type_frozen` |
| An account with entries can't be deleted | | ✓ | `ON DELETE RESTRICT` |

Two rules are Python-only on purpose:
- **Reversal date:** the database's clock is UTC and would disagree with your local date around midnight.
- **Reports:** these are reads, so there's nothing to block.

The design document has the full schema and trigger list: [DESIGN.md §2](DESIGN.md#2-database-schema).

### The expense and income tracker adds no new accounting rules

The tracker is built **on top of** the ledger, and the ledger's core files are unchanged. Every quick-add entry is an ordinary entry posted through `record_entry`. An expense debits an expense account and credits the account it was paid from. Income debits the asset account it was received into and credits an income account. So it's balanced, immutable once posted, and corrected only by `reverse_entry`. The tracker's own rules follow the same "Python first, database as backstop" pattern:

| Rule | Python | Database | Where |
|---|:---:|:---:|---|
| A keyword rule points at an **expense or income** account | ✓ | ✓ | `expenses.rules.add_rule`; triggers `keyword_rule_*_category` |
| Keywords are unique, ignoring case, spacing and punctuation | ✓ | ✓ | `canonical_keyword`; `UNIQUE COLLATE NOCASE` plus a canonical-form `CHECK` |
| The default "paid from" account is an **asset or liability** | ✓ | ✓ | `expenses.settings.set_default_paid_from`; triggers `paid_from_*_type` |
| The default "received into" account is an **asset** | ✓ | ✓ | `expenses.settings.set_default_received_into`; triggers `received_into_*_type` |
| An account used by a rule or a setting keeps a compatible type | | ✓ | trigger `expense_links_freeze_account_type` |
| Quick add needs exactly one amount above zero, and no future date | ✓ | | `expenses.quickadd.parse_quick_add`, `record_expense`, `record_income` |
| Income can't be received into a credit card (a liability) | ✓ | | `parse_quick_add`, `record_income` |

## Key design decisions

**Integer amounts.** Money is stored as whole cents: `12.34` is `1234`. Floating-point numbers can't represent most decimals exactly (in Python, `0.1 + 0.2` is `0.30000000000000004`), and a ledger that drifts by a fraction of a cent isn't balanced. Text is converted with `Decimal`, never `float()`, and the web page's live totals use integer maths too.

**Immutable posted entries.** Once posted, an entry is a permanent record. If posted entries could be changed, last month's balances and reports could silently change as well, and you'd lose the history of what was recorded and when. Freezing them keeps every report reproducible.

**Reversal instead of edit.** To fix a posted entry, you post its mirror image (every debit and credit swapped), which cancels it, then record the correct entry. The mistake, the correction and the date of the correction all stay visible. This is how paper ledgers have always been corrected. The reversal is dated the day you make it, because that's when the correction happened.

**Drafts.** An entry starts as a draft that you can edit, leave unbalanced, or delete. Drafts never affect balances. Posting is the single moment the rules are checked, and the database itself guards that step. That makes it possible to save half-finished work without weakening the rules.

**Quick add is a plain parser, not AI.** `parse_quick_add` is a pure function: the sentence, the keyword rules, the money-word accounts, the defaults and today's date go in, and an amount, kind (expense or income), category, account and date come out. The longest matching keyword wins, so "swiggy instamart" (Groceries) beats "swiggy" (Dining Out). A rule pointing at an income account makes the sentence income. The same input always gives the same answer, and every case is unit tested. When it isn't sure (no keyword, two amounts), it asks instead of guessing.

There are 114 smaller decisions, each with its reason, in [DESIGN.md §7](DESIGN.md#7-decision-log), [§9.12](DESIGN.md#912-decisions), [§10.8](DESIGN.md#108-decisions), [§11.6](DESIGN.md#116-decisions) and [§12.3](DESIGN.md#123-decisions).

## How to run it

You need Python 3.11 or newer. On Windows, in PowerShell:

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
```

(On macOS or Linux, use `.venv/bin/` instead of `.venv\Scripts\`.)

**Create your ledger** with the 20 starter accounts (Checking, Credit Card, Salary, Groceries, and so on), plus the tracker's Gifts Received and Gift Card:

```powershell
.venv\Scripts\ledger init --seed
```

This creates `ledger.sqlite3` in the current folder. To keep it elsewhere, set `LEDGER_DB` to a full path, or pass `--db PATH` to the CLI.

**Web app:**

```powershell
.venv\Scripts\python -m ledger.web
```

**Add a user** before you first sign in. It asks for the password twice and doesn't show it as you type:

```powershell
.venv\Scripts\ledger user add USERNAME
```

Then open http://127.0.0.1:5000 and sign in. The app is only reachable from your own computer, and every page needs you to be signed in.

**About the login:**
- Only a salted hash of each password is stored (werkzeug's `generate_password_hash`), never the password itself. Passwords need at least 8 characters. Usernames ignore case: one name in capitals or lower case is the same user.
- A failed sign-in always says "Incorrect username or password.", so it doesn't reveal whether the username exists.
- The session cookie is `HttpOnly` and `SameSite=Lax`, is signed with the secret key kept next to your ledger (`ledger.secret_key`, ignored by git), and ends when you close the browser. **Sign out** is in the navigation.
- There's no sign-up page and no default user. A ledger made before the login existed gets the users table automatically; just run `ledger user add`.

**Using the expense and income tracker:**

- **Quick add** (top of the dashboard). Type a sentence and press Add:
  - `spent 500 on dinner`: ₹500 to Dining Out, paid from your default account
  - `uber 230 cash`: ₹230 to Transport, paid from Cash
  - `1,200 groceries yesterday`: ₹1,200 to Groceries, dated yesterday
  - `rent 1,00,000 01/12 upi`: Indian grouping, a day-first date, paid from Checking
  - `salary 85,000`: ₹85,000 of Salary income, received into your default account
  - `got 5,000 gift from uncle in cash`: Gifts Received, into Cash
  - `gift card 2,000 from Priya`: Gifts Received, onto your Gift Card
  - `dinner 600 gift card`: Dining Out, paid with the Gift Card

  If a keyword matches, the entry is posted straight away and a card shows it (income or expense), with a one-click **Reverse**. If nothing matches (say `300 haircut`), nothing is posted yet: say whether it's **income or an expense**, pick the category, and tick **Remember** to save "haircut" as a rule for next time.

  Money words pick the account: `cash`, `savings`, `gift card`, `upi`/`bank` (Checking), and for expenses `card` (Credit Card). Income always goes into an asset account, so "salary 85,000 card" is refused.
- **Summary:** a month's income, spend and **net** (income − spend) at the top, then one statement: income per income account and its total, spend per category and its total, and the net, each against last month.
- **History:** the last 12 months as a chart with income and spend side by side, plus category-by-month tables for spend and income, with Income and Net rows.
- **Rules:** keyword → category rules, for expenses or income. Add or delete your own, or click **Add starter rules** for 156 expense keywords with Indian merchants (Swiggy, Zomato, Blinkit, Zepto, Uber, Ola, Jio, Airtel, Amazon, Flipkart and more) and 13 income keywords (salary, payroll, bonus, gift, shagun, interest and more).
- **Settings:** the default "paid from" account for expenses and the default "received into" account for income. If you leave "received into" unset, income goes to your paid-from account when that's an asset (a bank or cash account). Money words in the sentence override both.
- **Books:** Accounts (with the books-balance check), Journal, Trial balance and **Balance sheet**.
- **Balance sheet** (under Books): assets, liabilities and equity on any date (today by default), each with its accounts and a total. Equity includes **Earnings to date**, all posted income minus all posted expenses up to that date. It's worked out on the page, and no closing entry is posted. It also shows your **net worth** (assets − liabilities) and checks that assets equal liabilities plus equity.

**Already have a ledger from before the tracker, or from before income?** Just start the web app: it adds or updates the tracker's tables on the first page load. Then click **Add starter rules** on the Rules page (it also adds the Gifts Received and Gift Card accounts if they're missing), and choose both defaults on Settings. (`ledger init --seed` does all of this too, and never touches your existing accounts, rules or entries.)

**Command-line tool:**

```powershell
.venv\Scripts\ledger entry add --desc "Opening balance" --debit Checking 1000 --credit "Opening Balance" 1000
.venv\Scripts\ledger entry add --desc "Groceries" --debit Groceries 54.20 --credit Checking 54.20
.venv\Scripts\ledger journal
.venv\Scripts\ledger entry reverse 2
.venv\Scripts\ledger trial-balance
.venv\Scripts\ledger --help
```

The web app and the CLI use the same ledger file, so anything you add in one shows up in the other.

**Your data stays out of git.** `.gitignore` excludes `*.sqlite3` (and SQLite's `-journal`, `-wal` and `-shm` side files), `*.sqlite`, `*.db` and the web app's `*.secret_key`. If you point `LEDGER_DB` at a file with a different extension, keep it outside this folder.

## How to run the tests

```powershell
.venv\Scripts\python -m pytest
```

All 975 tests should pass in about a minute. They cover:
- every rule, tested through Python and again with raw SQL against the database
- property tests (Hypothesis) that build random ledgers and check they always balance
- the CLI
- the quick-add parser: about 160 cases, covering amounts, Indian grouping, keywords, money words, income, dates and errors
- the income and spending reports, the balance sheet, and the chart geometry
- every web page and action, through Flask's test client
- the login: sign-in success, wrong password, unknown user, protected pages redirecting, sign-out, CSRF on the form, the cookie flags, and that only a hash is stored. Test passwords are made up at run time.

If Node.js is installed, one extra test checks the web form's amount maths against Python's; without Node it's skipped.

## Out of scope

- **Multi-currency.** One currency only (rupees, shown with `₹`), with no exchange rates.
- **Tax.** No tax categories, calculations or reports.
- **Period close.** No closing of months or years and no locked periods. Reports are computed from all posted entries up to an optional "as of" date; the balance sheet shows earnings to date as a computed line instead.

## How it was built

This was built with [Claude Code](https://claude.com/claude-code), working with me. The process:

1. **A design came first, reviewed before any code.** The tables, rules, functions and build order were proposed, questioned and changed in review. For example, the CLI became a required part, and the reversal date became "always today". The design was approved before the first line of code.
2. **The build happened in small, tested slices.** There were 19 slices, from project setup and money parsing through posting, reversal, reports, the CLI and each web page. Each slice is its own commit with its own tests, and the full test suite passed at the end of every slice.
3. **The expense tracker came the same way.** Its design was written into [DESIGN.md §9](DESIGN.md#9-expense-tracker-extension) and committed first. Then it was built in 9 more slices (19–27): rupees and Indian grouping, keyword rules, the rules page, settings, the parser, quick add, the monthly summary, the history chart, and navigation. The core was left untouched.
4. **Income recording followed the same pattern.** [DESIGN.md §10](DESIGN.md#10-income-recording-extension) came first, then 7 slices (28–34): the new starter accounts, income rules, the received-into setting, the parser, quick add, the monthly summary and the history. The core was still left untouched.
5. **The login came the same way.** [DESIGN.md §11](DESIGN.md#11-login-extension) first, then 4 slices (35–38): the users table, `ledger user add`, the login page, and protecting every page.
6. **Decisions were recorded as they were made.** Anything decided during the build that the design didn't specify is in [DESIGN.md §7](DESIGN.md#7-decision-log), [§9.12](DESIGN.md#912-decisions), [§10.8](DESIGN.md#108-decisions) and [§11.6](DESIGN.md#116-decisions), with the reason and the alternative not taken, so it could be reviewed afterwards.

The git history shows the slices in order (`git log --oneline`).
