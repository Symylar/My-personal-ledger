"""Property tests: random ledgers must always obey the double-entry rules."""

from datetime import date

from hypothesis import given, settings
from hypothesis import strategies as st

from ledger.accounts import create_account
from ledger.db import connect, init_schema
from ledger.entries import Line, create_draft, record_entry, reverse_entry
from ledger.money import format_amount, parse_amount
from ledger.reports import account_balance, totals_by_type, trial_balance

ACCOUNTS = [
    ("Checking", "asset"), ("Cash", "asset"), ("Credit Card", "liability"),
    ("Opening Balance", "equity"), ("Salary", "income"), ("Groceries", "expense"),
    ("Rent", "expense"),
]
amounts = st.integers(min_value=1, max_value=10_000_000)  # up to 100,000.00


@st.composite
def balanced_lines(draw):
    """2-6 lines on random accounts whose debits and credits are equal."""
    debits = draw(st.lists(amounts, min_size=1, max_size=3))
    total = sum(debits)
    # Split the same total into 1-3 positive credit pieces.
    pieces = draw(st.integers(min_value=1, max_value=min(3, total)))
    cuts = []
    if pieces > 1:  # total >= 2 here, so there is room for cut points
        cuts = sorted(draw(st.sets(st.integers(1, total - 1), min_size=pieces - 1, max_size=pieces - 1)))
    bounds = [0, *cuts, total]
    credits = [b - a for a, b in zip(bounds, bounds[1:])]
    account = st.integers(min_value=0, max_value=len(ACCOUNTS) - 1)
    return [("debit", draw(account), d) for d in debits] + [("credit", draw(account), c) for c in credits]


entry_spec = st.tuples(
    st.dates(min_value=date(2020, 1, 1), max_value=date(2026, 12, 31)),
    balanced_lines(),
    st.sampled_from(["post", "post", "post", "draft", "post-and-reverse"]),
)


def _fresh_ledger():
    conn = connect(":memory:")
    init_schema(conn)
    ids = [create_account(conn, name, type_) for name, type_ in ACCOUNTS]
    return conn, ids


def _lines(spec, ids):
    return [Line(ids[i], **{side: amount}) for side, i, amount in spec]


@settings(max_examples=150, deadline=None)
@given(st.lists(entry_spec, min_size=0, max_size=12))
def test_random_ledgers_always_balance(specs):
    conn, ids = _fresh_ledger()
    try:
        for day, spec, action in specs:
            lines = _lines(spec, ids)
            if action == "draft":
                create_draft(conn, day, "draft", lines)
                continue
            entry_id = record_entry(conn, day, "entry", lines)
            if action == "post-and-reverse":
                reverse_entry(conn, entry_id)

        tb = trial_balance(conn)
        assert tb.is_balanced

        t = totals_by_type(conn)
        assert t["asset"] == t["liability"] + t["equity"] + t["income"] - t["expense"]

        # Balances depend on posted, unreversed entries only: drafts and
        # reversed pairs contribute nothing.
        expected = {i: 0 for i in ids}
        for _, spec, action in specs:
            if action == "post":
                for side, i, amount in spec:
                    expected[ids[i]] += amount if side == "debit" else -amount
        for (name, type_), account_id in zip(ACCOUNTS, ids):
            net = expected[account_id]
            want = net if type_ in ("asset", "expense") else -net
            assert account_balance(conn, account_id) == want, name
    finally:
        conn.close()


@given(st.integers(min_value=-10**15, max_value=10**15))
def test_amount_text_round_trip(minor):
    assert parse_amount(format_amount(minor)) == minor
    assert parse_amount(format_amount(minor, thousands=True)) == minor
