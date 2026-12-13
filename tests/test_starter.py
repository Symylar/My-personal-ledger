"""The tracker's starter accounts (DESIGN.md §10.2), beside the core's starter chart."""

import pytest

from ledger.accounts import create_account, get_account_by_name, list_accounts
from ledger.expenses.starter import TRACKER_ACCOUNTS, seed_tracker_accounts
from ledger.seed import STARTER_ACCOUNTS, seed_chart_of_accounts


def test_tracker_accounts_are_gifts_received_and_gift_card():
    assert TRACKER_ACCOUNTS == (("Gifts Received", "income"), ("Gift Card", "asset"))
    core = {name.lower() for name, _ in STARTER_ACCOUNTS}
    assert not core & {name.lower() for name, _ in TRACKER_ACCOUNTS}  # no clash with the core chart


def test_seed_creates_them_with_their_types(conn):
    assert seed_tracker_accounts(conn) == ["Gifts Received", "Gift Card"]
    assert get_account_by_name(conn, "Gifts Received").type == "income"
    assert get_account_by_name(conn, "Gift Card").type == "asset"


def test_seed_is_idempotent(conn):
    seed_chart_of_accounts(conn)
    seed_tracker_accounts(conn)
    before = list_accounts(conn)
    assert seed_tracker_accounts(conn) == []
    assert list_accounts(conn) == before
    assert len(before) == len(STARTER_ACCOUNTS) + len(TRACKER_ACCOUNTS)


def test_seed_skips_an_existing_name_whatever_its_type(conn):
    create_account(conn, "gift card", "liability")  # yours, kept as it is (names ignore case)
    assert seed_tracker_accounts(conn) == ["Gifts Received"]
    assert get_account_by_name(conn, "Gift Card").type == "liability"


def test_seed_rolls_back_as_a_whole(conn, monkeypatch):
    import ledger.expenses.starter as starter

    calls = []

    def flaky(c, name, type_):
        calls.append(name)
        if len(calls) == 2:
            raise RuntimeError("boom")
        return create_account(c, name, type_)

    monkeypatch.setattr(starter, "create_account", flaky)
    with pytest.raises(RuntimeError):
        seed_tracker_accounts(conn)
    assert list_accounts(conn) == []
