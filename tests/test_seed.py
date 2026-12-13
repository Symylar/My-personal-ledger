from ledger.accounts import ACCOUNT_TYPES, create_account, get_account_by_name, list_accounts
from ledger.seed import STARTER_ACCOUNTS, seed_chart_of_accounts


def test_seed_creates_every_starter_account_with_its_type(conn):
    assert seed_chart_of_accounts(conn) == len(STARTER_ACCOUNTS)
    for name, type_ in STARTER_ACCOUNTS:
        assert get_account_by_name(conn, name).type == type_


def test_starter_accounts_cover_all_five_types():
    assert {type_ for _, type_ in STARTER_ACCOUNTS} == set(ACCOUNT_TYPES)


def test_starter_names_are_flat_and_unique():
    names = [name for name, _ in STARTER_ACCOUNTS]
    assert all(":" not in n and n == n.strip() and n for n in names)
    assert len({n.lower() for n in names}) == len(names)


def test_starter_includes_opening_balance_equity():
    assert ("Opening Balance", "equity") in STARTER_ACCOUNTS


def test_seeding_twice_creates_nothing_the_second_time(conn):
    seed_chart_of_accounts(conn)
    assert seed_chart_of_accounts(conn) == 0
    assert len(list_accounts(conn)) == len(STARTER_ACCOUNTS)


def test_existing_accounts_are_left_alone(conn):
    own_id = create_account(conn, "groceries", "expense")  # same name, different case
    mine = create_account(conn, "Pet Care", "expense")
    created = seed_chart_of_accounts(conn)
    assert created == len(STARTER_ACCOUNTS) - 1
    assert get_account_by_name(conn, "Groceries").id == own_id
    assert get_account_by_name(conn, "Groceries").name == "groceries"
    assert get_account_by_name(conn, "Pet Care").id == mine
