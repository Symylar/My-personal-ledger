"""Quick add for income on the dashboard (DESIGN.md §10.5)."""

from datetime import date
from html import unescape

import pytest

import ledger.entries
from ledger.db import connect
from ledger.entries import get_entry, list_entries
from ledger.expenses.rules import rules_map, seed_keyword_rules
from ledger.expenses.settings import set_default_paid_from, set_default_received_into
from ledger.expenses.starter import seed_tracker_accounts
from ledger.reports import account_balance

TODAY = date(2026, 12, 13)


@pytest.fixture(autouse=True)
def pinned_today(monkeypatch):
    monkeypatch.setattr(ledger.entries, "_today", lambda: TODAY)


@pytest.fixture
def conn(db_path, client):
    client.get("/")  # adds the tracker tables
    c = connect(str(db_path))
    yield c
    c.close()


@pytest.fixture
def acc(conn):
    seed_tracker_accounts(conn)
    seed_keyword_rules(conn)
    ids = {r["name"]: r["id"] for r in conn.execute("SELECT id, name FROM accounts")}
    set_default_paid_from(conn, ids["Credit Card"])
    set_default_received_into(conn, ids["Checking"])
    return ids


def entry_count(conn):
    return conn.execute("SELECT COUNT(*) FROM journal_entries").fetchone()[0]


def lines(conn, entry_id):
    return [(l.account_id, l.debit, l.credit) for l in get_entry(conn, entry_id).lines]


# --- the examples from the brief ----------------------------------------------------------

@pytest.mark.parametrize(
    "text, debit, credit, amount, description",
    [
        ("salary 85,000", "Checking", "Salary", 8500000, "Salary"),
        ("got 5,000 gift from uncle in cash", "Cash", "Gifts Received", 500000, "Gift from uncle"),
        ("gift card 2,000 from Priya", "Gift Card", "Gifts Received", 200000, "Gift card from Priya"),
        ("dinner 600 gift card", "Dining Out", "Gift Card", 60000, "Dinner"),
    ],
)
def test_examples_post_straight_away(client, conn, acc, text, debit, credit, amount, description):
    resp = client.post("/quick-add", data={"text": text})
    assert resp.status_code == 303
    (entry,) = list_entries(conn)
    assert resp.headers["Location"].endswith(f"/?posted={entry.id}")
    assert lines(conn, entry.id) == [(acc[debit], amount, 0), (acc[credit], 0, amount)]
    assert get_entry(conn, entry.id).description == description


def test_income_card_shows_what_was_posted_with_reverse(client, conn, acc):
    resp = client.post("/quick-add", data={"text": "salary 85,000"})
    html = client.get(resp.headers["Location"]).get_data(as_text=True)
    card = html[html.index('class="posted-card"'):]
    assert "Posted income" in card and "₹85,000.00" in card
    assert card.index("Checking") < card.index("←") < card.index("Salary")  # into ← from
    (entry,) = list_entries(conn)
    assert f'action="/quick-add/{entry.id}/reverse"' in card


def test_expense_card_says_expense(client, conn, acc):
    resp = client.post("/quick-add", data={"text": "dinner 600 gift card"})
    html = client.get(resp.headers["Location"]).get_data(as_text=True)
    assert "Posted expense" in html[html.index('class="posted-card"'):]


def test_one_click_reverse_of_income(client, conn, acc):
    client.post("/quick-add", data={"text": "salary 85,000"})
    (entry,) = list_entries(conn)
    resp = client.post(f"/quick-add/{entry.id}/reverse")
    assert resp.status_code == 303
    assert account_balance(conn, acc["Checking"]) == 0 and account_balance(conn, acc["Salary"]) == 0
    html = client.get(f"/?posted={entry.id}").get_data(as_text=True)
    card = html[html.index('class="posted-card"'):]
    assert "Reversed income" in card and "/reverse" not in card


def test_income_into_a_credit_card_is_refused(client, conn, acc):
    resp = client.post("/quick-add", data={"text": "salary 85,000 card"})
    html = unescape(resp.get_data(as_text=True))
    assert resp.status_code == 400 and "Income can't go into Credit Card" in html
    assert entry_count(conn) == 0


# --- no keyword: income or expense?, then the category ------------------------------------

def test_choosing_income_asks_for_an_income_account(client, conn, acc):
    resp = client.post("/quick-add", data={"text": "15,000 freelance", "kind": "income"})
    html = resp.get_data(as_text=True)
    assert resp.status_code == 200 and entry_count(conn) == 0
    assert "Which income is ₹15,000.00 for “Freelance”?" in html
    assert 'name="kind" value="income"' in html and "Post income" in html
    category = html[html.index('id="confirm-category"'):html.index("</select>", html.index('id="confirm-category"'))]
    assert "Salary" in category and "Gifts Received" in category and "Groceries" not in category
    money = html[html.index('id="confirm-money"'):html.index("</select>", html.index('id="confirm-money"'))]
    assert 'name="received_into"' in money and f'<option value="{acc["Checking"]}" selected>' in money
    assert "Savings" in money and "Credit Card" not in money  # assets only
    assert 'name="keyword" value="freelance"' in html


def test_choosing_expense_asks_for_an_expense_category(client, conn, acc):
    html = client.post("/quick-add", data={"text": "300 haircut", "kind": "expense"}).get_data(as_text=True)
    assert 'name="kind" value="expense"' in html and "Post expense" in html
    money = html[html.index('id="confirm-money"'):html.index("</select>", html.index('id="confirm-money"'))]
    assert 'name="paid_from"' in money and f'<option value="{acc["Credit Card"]}" selected>' in money


def test_a_bad_kind_is_asked_again(client, conn, acc):
    html = client.post("/quick-add", data={"text": "300 haircut", "kind": "transfer"}).get_data(as_text=True)
    assert "income or an expense?" in html


def test_a_keyword_decides_the_kind_whatever_was_chosen(client, conn, acc):
    resp = client.post("/quick-add", data={"text": "salary 100", "kind": "expense"})
    assert resp.status_code == 303 and account_balance(conn, acc["Salary"]) == 10000


def income_confirm(acc, **overrides):
    data = {"text": "15,000 freelance", "kind": "income", "amount": "15,000", "date": "2026-12-13",
            "description": "Freelance", "category": acc["Other Income"], "received_into": acc["Savings"],
            "keyword": "freelance", "remember": "1", "needs_category": "1"}
    data.update(overrides)
    return data


def test_confirm_income_posts_and_saves_the_rule(client, conn, acc):
    resp = client.post("/quick-add/confirm", data=income_confirm(acc))
    assert resp.status_code == 303
    (entry,) = list_entries(conn)
    assert lines(conn, entry.id) == [(acc["Savings"], 1500000, 0), (acc["Other Income"], 0, 1500000)]
    assert rules_map(conn)["freelance"] == acc["Other Income"]
    assert "Saved “freelance” as a keyword rule" in client.get(resp.headers["Location"]).get_data(as_text=True)
    # next time it's automatic, and income
    resp = client.post("/quick-add", data={"text": "freelance 9,000"})
    assert resp.status_code == 303 and account_balance(conn, acc["Other Income"]) == 2400000


@pytest.mark.parametrize(
    "overrides, message",
    [
        ({"category": ""}, "Choose a category"),
        ({"received_into": ""}, "Choose where the money went"),
        ({"category": "GROCERIES"}, "isn't an income account"),
        ({"received_into": "CREDIT CARD"}, "isn't an asset account"),
        ({"keyword": "salary"}, "already a rule"),
        ({"amount": "0"}, "more than zero"),
    ],
)
def test_confirm_income_errors_post_nothing(client, conn, acc, overrides, message):
    for key, value in overrides.items():
        if value in ("GROCERIES", "CREDIT CARD"):
            overrides[key] = acc[value.title()]
    resp = client.post("/quick-add/confirm", data=income_confirm(acc, **overrides))
    html = unescape(resp.get_data(as_text=True))
    assert resp.status_code == 400 and message in html
    assert entry_count(conn) == 0 and "freelance" not in rules_map(conn)
    assert 'name="kind" value="income"' in html and 'name="received_into"' in html  # still asking about income


def test_income_known_but_no_received_into_asks_only_that(client, conn, acc):
    set_default_received_into(conn, None)
    html = client.post("/quick-add", data={"text": "salary 85,000"}).get_data(as_text=True)
    assert entry_count(conn) == 0 and "Where did ₹85,000.00 go?" in html
    assert f'<option value="{acc["Salary"]}" selected>' in html and 'name="remember"' not in html
    resp = client.post("/quick-add/confirm", data={
        "text": "salary 85,000", "kind": "income", "amount": "85,000.00", "date": "2026-12-13",
        "description": "Salary", "category": acc["Salary"], "received_into": acc["Savings"], "needs_money": "1"})
    assert resp.status_code == 303 and account_balance(conn, acc["Savings"]) == 8500000


def test_dashboard_box_mentions_income(client):
    html = client.get("/").get_data(as_text=True)
    assert "Quick add an expense or income" in html and "salary 85,000" in html


# --- a ledger with only a paid-from default (made before income existed) ------------------

def test_income_rule_posts_into_the_paid_from_bank_when_no_received_into_is_set(client, conn, acc):
    """'cut 1000' with cut -> Interest and paid-from Bank must deposit into Bank, not ask."""
    from ledger.accounts import create_account
    from ledger.expenses.rules import add_rule

    bank = create_account(conn, "Bank", "asset")
    set_default_paid_from(conn, bank)
    set_default_received_into(conn, None)
    add_rule(conn, "cut", acc["Interest"])
    resp = client.post("/quick-add", data={"text": "cut 1000"})
    assert resp.status_code == 303
    (entry,) = list_entries(conn)
    assert lines(conn, entry.id) == [(bank, 100000, 0), (acc["Interest"], 0, 100000)]
    html = client.get(resp.headers["Location"]).get_data(as_text=True)
    assert "Posted income" in html and "Bank" in html


def test_card_paid_from_does_not_receive_income(client, conn, acc):
    set_default_received_into(conn, None)  # paid-from is the Credit Card in this fixture
    html = client.post("/quick-add", data={"text": "salary 85,000"}).get_data(as_text=True)
    assert entry_count(conn) == 0 and "Where did ₹85,000.00 go?" in html


def test_settings_page_shows_the_fallback(client, conn, acc):
    set_default_paid_from(conn, acc["Savings"])
    set_default_received_into(conn, None)
    html = client.get("/settings").get_data(as_text=True)
    assert "Same as paid from (Savings)" in html
    assert "Currently: <strong>Savings</strong> (your paid-from account" in html
