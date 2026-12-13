"""Command-line interface: `ledger <command> ...`.

A thin layer over the library. It never writes SQL; every rule lives in
the library, so it applies here too. Exit codes: 0 ok, 1 ledger error,
2 bad usage (from argparse).
"""

import argparse
import getpass
import os
import sqlite3
import sys
from pathlib import Path

from ledger import entries, reports
from ledger.accounts import ACCOUNT_TYPES, create_account, get_account_by_name, list_accounts
from ledger.auth import init_auth_schema
from ledger.auth.users import check_password_rules, clean_username, create_user
from ledger.db import DEFAULT_DB, connect, init_schema
from ledger.entries import ENTRY_STATUSES, Line
from ledger.expenses import init_expense_schema
from ledger.expenses.rules import seed_keyword_rules
from ledger.expenses.settings import seed_default_paid_from, seed_default_received_into
from ledger.expenses.starter import seed_tracker_accounts
from ledger.errors import LedgerError
from ledger.inr import format_inr, parse_inr_amount
from ledger.seed import seed_chart_of_accounts


class CliError(LedgerError):
    """A problem with the command line's own inputs (e.g. no ledger file)."""


def _money(minor: int) -> str:
    return format_inr(minor, symbol=False)  # no ₹: not every console can print it


def _table(headers: list[str], rows: list[list[str]], right: set[int] = frozenset()) -> str:
    """Plain aligned columns. Columns in `right` are right-aligned (amounts)."""
    widths = [max([len(h)] + [len(r[i]) for r in rows]) for i, h in enumerate(headers)]

    def fmt(cells):
        return "  ".join(
            c.rjust(w) if i in right else c.ljust(w) for i, (c, w) in enumerate(zip(cells, widths))
        ).rstrip()

    lines = [fmt(headers), fmt(["-" * w for w in widths])]
    lines += [fmt(r) for r in rows]
    return "\n".join(lines)


def _account_names(conn) -> dict[int, str]:
    return {a.id: a.name for a in list_accounts(conn)}


# --- commands -------------------------------------------------------------------

def cmd_init(conn, args, out):
    init_schema(conn)
    init_expense_schema(conn)
    init_auth_schema(conn)
    print(f"Ledger ready at {args.db}", file=out)
    if args.seed:
        created = seed_chart_of_accounts(conn)
        print(f"Added {created} starter accounts", file=out)
        tracker = seed_tracker_accounts(conn)
        if tracker:
            print(f"Added tracker accounts: {', '.join(tracker)}", file=out)
        print(f"Added {seed_keyword_rules(conn)} starter keyword rules", file=out)
        if seed_default_paid_from(conn):
            print("Quick add pays from Checking by default", file=out)
        if seed_default_received_into(conn):
            print("Quick add receives income into Checking by default", file=out)


def cmd_user_add(conn, args, out):
    """Add a web-app user. The password is read twice without echo and never printed."""
    init_auth_schema(conn)  # ledgers made before login existed
    name = clean_username(args.username)
    try:
        password = getpass.getpass(f"Password for {name}: ")
        check_password_rules(password)
        if getpass.getpass("Repeat the password: ") != password:
            raise CliError("the passwords didn't match; no user added")
    except EOFError:
        raise CliError("no password given; no user added") from None
    user_id = create_user(conn, name, password)
    print(f"Added user #{user_id} {name}. Sign in at http://127.0.0.1:5000/login", file=out)


def cmd_accounts_list(conn, args, out):
    rows = [
        [b.name, b.type, _money(b.balance)]
        for b in reports.balances_by_account(conn)
        if args.type is None or b.type == args.type
    ]
    if not rows:
        print("No accounts yet. Add one with `ledger accounts add NAME TYPE`.", file=out)
        return
    print(_table(["Account", "Type", "Balance"], rows, right={2}), file=out)


def cmd_accounts_add(conn, args, out):
    account_id = create_account(conn, args.name, args.type)
    print(f"Created account #{account_id} {args.name.strip()} ({args.type})", file=out)


def _lines_from_args(conn, debits, credits) -> list[Line]:
    lines = []
    for side, pairs in (("debit", debits or []), ("credit", credits or [])):
        for name, amount_text in pairs:
            account = get_account_by_name(conn, name)
            lines.append(Line(account.id, **{side: parse_inr_amount(amount_text)}))
    return lines


def cmd_entry_add(conn, args, out):
    lines = _lines_from_args(conn, args.debit, args.credit)
    entry_date = args.date if args.date is not None else entries._today()
    if args.draft:
        entry_id = entries.create_draft(conn, entry_date, args.desc, lines)
        print(f"Saved draft #{entry_id}", file=out)
    else:
        entry_id = entries.record_entry(conn, entry_date, args.desc, lines)
        print(f"Posted entry #{entry_id}", file=out)


def cmd_entry_show(conn, args, out):
    e = entries.get_entry(conn, args.id)
    names = _account_names(conn)
    status = f"posted {e.posted_at}" if e.is_posted else "draft"
    print(f"Entry #{e.id}  {e.entry_date}  {e.description}  [{status}]", file=out)
    rows = [
        [names[l.account_id], _money(l.debit) if l.debit else "", _money(l.credit) if l.credit else ""]
        for l in e.lines
    ]
    rows.append(["Totals", _money(e.total_debit), _money(e.total_credit)])
    print(_table(["Account", "Debit", "Credit"], rows, right={1, 2}), file=out)
    if e.reverses_entry_id is not None:
        print(f"Reverses #{e.reverses_entry_id}", file=out)
    if e.reversed_by_entry_id is not None:
        print(f"Reversed by #{e.reversed_by_entry_id}", file=out)


def cmd_entry_post(conn, args, out):
    entries.post_entry(conn, args.id)
    print(f"Posted entry #{args.id}", file=out)


def cmd_entry_delete(conn, args, out):
    entries.delete_draft(conn, args.id)
    print(f"Deleted draft #{args.id}", file=out)


def cmd_entry_reverse(conn, args, out):
    new_id = entries.reverse_entry(conn, args.id, args.desc)
    rev = entries.get_entry(conn, new_id)
    print(f"Posted reversal #{new_id} of #{args.id}, dated {rev.entry_date}", file=out)


def cmd_journal(conn, args, out):
    account_id = get_account_by_name(conn, args.account).id if args.account else None
    found = entries.list_entries(conn, status=args.status, account_id=account_id, limit=args.limit)
    if not found:
        print("No entries.", file=out)
        return
    rows = []
    for e in found:
        note = ""
        if e.reversed_by_entry_id is not None:
            note = f" (reversed by #{e.reversed_by_entry_id})"
        rows.append([str(e.id), e.entry_date, e.description + note, e.status, _money(e.total_debit)])
    print(_table(["#", "Date", "Description", "Status", "Amount"], rows, right={0, 4}), file=out)


def cmd_balance(conn, args, out):
    account = get_account_by_name(conn, args.account)
    balance = reports.account_balance(conn, account.id, as_of=args.as_of)
    suffix = f" as of {args.as_of}" if args.as_of else ""
    print(f"{account.name} ({account.type}): {_money(balance)}{suffix}", file=out)


def cmd_trial_balance(conn, args, out):
    tb = reports.trial_balance(conn, as_of=args.as_of)
    rows = [
        [r.name, r.type, _money(r.debit) if r.debit else "", _money(r.credit) if r.credit else ""]
        for r in tb.rows
        if args.all or r.debit or r.credit
    ]
    rows.append(["Totals", "", _money(tb.total_debit), _money(tb.total_credit)])
    title = f"Trial balance as of {tb.as_of}" if tb.as_of else "Trial balance"
    print(title, file=out)
    print(_table(["Account", "Type", "Debit", "Credit"], rows, right={2, 3}), file=out)
    print("Balanced" if tb.is_balanced else "NOT BALANCED", file=out)


# --- argument parsing ---------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="ledger", description="Personal double-entry ledger")
    p.add_argument(
        "--db",
        default=os.environ.get("LEDGER_DB", DEFAULT_DB),
        help=f"ledger file (default: $LEDGER_DB or {DEFAULT_DB})",
    )
    sub = p.add_subparsers(dest="command", required=True, metavar="COMMAND")

    s = sub.add_parser("init", help="create the ledger file")
    s.add_argument("--seed", action="store_true", help="add the starter accounts and keyword rules")
    s.set_defaults(func=cmd_init, needs_existing=False)

    usr = sub.add_parser("user", help="add a user who can sign in to the web app")
    usr_sub = usr.add_subparsers(dest="user_command", required=True, metavar="ACTION")
    s = usr_sub.add_parser("add", help="add a user; asks for the password twice, without showing it")
    s.add_argument("username")
    s.set_defaults(func=cmd_user_add)

    acc = sub.add_parser("accounts", help="list or add accounts")
    acc_sub = acc.add_subparsers(dest="accounts_command", required=True, metavar="ACTION")
    s = acc_sub.add_parser("list", help="accounts with balances")
    s.add_argument("--type", choices=ACCOUNT_TYPES)
    s.set_defaults(func=cmd_accounts_list)
    s = acc_sub.add_parser("add", help="create an account")
    s.add_argument("name")
    s.add_argument("type", choices=ACCOUNT_TYPES)
    s.set_defaults(func=cmd_accounts_add)

    ent = sub.add_parser("entry", help="add, show, post, delete or reverse entries")
    ent_sub = ent.add_subparsers(dest="entry_command", required=True, metavar="ACTION")
    s = ent_sub.add_parser("add", help="record an entry (posted unless --draft)")
    s.add_argument("--date", help="YYYY-MM-DD (default: today)")
    s.add_argument("--desc", required=True, help="description")
    s.add_argument("--debit", nargs=2, action="append", metavar=("ACCOUNT", "AMOUNT"))
    s.add_argument("--credit", nargs=2, action="append", metavar=("ACCOUNT", "AMOUNT"))
    s.add_argument("--draft", action="store_true", help="save as a draft instead of posting")
    s.set_defaults(func=cmd_entry_add)
    for name, func, help_ in [
        ("show", cmd_entry_show, "show an entry and its lines"),
        ("post", cmd_entry_post, "post a draft"),
        ("delete", cmd_entry_delete, "delete a draft"),
    ]:
        s = ent_sub.add_parser(name, help=help_)
        s.add_argument("id", type=int)
        s.set_defaults(func=func)
    s = ent_sub.add_parser("reverse", help="reverse a posted entry (dated today)")
    s.add_argument("id", type=int)
    s.add_argument("--desc", help="description (default: 'Reversal of #ID: ...')")
    s.set_defaults(func=cmd_entry_reverse)

    s = sub.add_parser("journal", help="list entries, newest first")
    s.add_argument("--status", choices=ENTRY_STATUSES)
    s.add_argument("--account", help="only entries touching this account")
    s.add_argument("--limit", type=int)
    s.set_defaults(func=cmd_journal)

    s = sub.add_parser("balance", help="one account's balance")
    s.add_argument("account")
    s.add_argument("--as-of", help="YYYY-MM-DD")
    s.set_defaults(func=cmd_balance)

    s = sub.add_parser("trial-balance", help="debit and credit totals per account")
    s.add_argument("--as-of", help="YYYY-MM-DD")
    s.add_argument("--all", action="store_true", help="include accounts with a zero balance")
    s.set_defaults(func=cmd_trial_balance)
    return p


def _safe_streams() -> None:
    """Never crash printing '≠' or similar to a console that can't show it."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass


def _printable(message: str, stream) -> str:
    """Swap '≠' for '!=' when the stream's encoding can't show it (e.g. Windows pipes)."""
    try:
        message.encode(getattr(stream, "encoding", None) or "utf-8")
    except (UnicodeEncodeError, LookupError):
        message = message.replace("≠", "!=")
    return message


def main(argv: list[str] | None = None) -> int:
    _safe_streams()
    args = build_parser().parse_args(argv)
    out = sys.stdout
    try:
        if getattr(args, "needs_existing", True) and not Path(args.db).exists():
            raise CliError(f"no ledger at {args.db}; run `ledger init` first")
        conn = connect(args.db)
        try:
            args.func(conn, args, out)
        finally:
            conn.close()
    except LedgerError as err:
        print(_printable(f"error: {err}", sys.stderr), file=sys.stderr)
        return 1
    except sqlite3.DatabaseError as err:
        print(f"error: database problem: {err}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
