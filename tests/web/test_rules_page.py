"""The keyword rules page."""

import pytest

from ledger.db import connect
from ledger.expenses.rules import STARTER_INCOME_RULES, STARTER_RULES, add_rule, list_rules


@pytest.fixture
def conn(db_path, client):
    client.get("/")  # first request adds the expense tables to the ledger
    c = connect(str(db_path))
    yield c
    c.close()


@pytest.fixture
def acc(conn):
    return {r["name"]: r["id"] for r in conn.execute("SELECT id, name FROM accounts")}


def test_existing_ledger_gets_the_expense_tables_on_first_request(client, db_path):
    client.get("/rules")
    c = connect(str(db_path))
    assert c.execute("SELECT COUNT(*) FROM keyword_rules").fetchone()[0] == 0
    c.close()


def test_empty_page_offers_starter_rules(client):
    html = client.get("/rules").get_data(as_text=True)
    assert "No rules yet" in html and 'action="/rules/seed"' in html


def test_rules_link_in_nav(client):
    assert 'href="/rules"' in client.get("/").get_data(as_text=True)


def test_list_is_grouped_by_category(client, conn, acc):
    add_rule(conn, "haircut", acc["Other Expenses"])
    add_rule(conn, "swiggy", acc["Dining Out"])
    add_rule(conn, "zomato", acc["Dining Out"])
    html = client.get("/rules").get_data(as_text=True)
    assert "3 rules" in html
    html = html[html.index("<table"):]
    assert html.index("Dining Out") < html.index("swiggy") < html.index("zomato") < html.index("Other Expenses")


def test_category_choices_are_expense_and_income_accounts(client):
    html = client.get("/rules").get_data(as_text=True)
    select = html[html.index('id="account_id"'):html.index("</select>", html.index('id="account_id"'))]
    assert select.index('<optgroup label="Expenses">') < select.index("Groceries")
    assert select.index("Groceries") < select.index('<optgroup label="Income">') < select.index("Salary")
    assert "Checking" not in select and "Credit Card" not in select and "Opening Balance" not in select


def test_add_income_rule_is_listed_under_income(client, conn, acc):
    client.post("/rules", data={"keyword": "Payroll", "account_id": acc["Salary"]})
    add_rule(conn, "haircut", acc["Other Expenses"])
    html = client.get("/rules").get_data(as_text=True)
    assert "2 rules" in html
    assert html.index("Expense rules") < html.index("rule haircut") < html.index("Income rules") < html.index("rule payroll")


def test_only_the_kinds_with_rules_get_a_table(client, conn, acc):
    add_rule(conn, "payroll", acc["Salary"])
    html = client.get("/rules").get_data(as_text=True)
    assert "Income rules" in html and "Expense rules" not in html


def test_add_rule(client, conn, acc):
    resp = client.post("/rules", data={"keyword": "  Hair Cut ", "account_id": acc["Other Expenses"]})
    assert resp.status_code == 303 and resp.headers["Location"].endswith("/rules")
    assert [(r.keyword, r.account_id) for r in list_rules(conn)] == [("hair cut", acc["Other Expenses"])]
    assert "Added a rule" in client.get("/rules").get_data(as_text=True)


@pytest.mark.parametrize(
    "keyword, account, message",
    [
        ("cash", "Other Expenses", "already means something"),
        ("500", "Other Expenses", "at least one letter"),
        ("haircut", "Checking", "rules need an expense or income account"),
        ("haircut", None, "Choose a category"),
    ],
)
def test_add_rule_errors_keep_your_input(client, conn, acc, keyword, account, message):
    data = {"keyword": keyword, "account_id": acc[account] if account else ""}
    resp = client.post("/rules", data=data)
    html = resp.get_data(as_text=True)
    assert resp.status_code == 400 and message in html
    assert f'value="{keyword}"' in html
    assert list_rules(conn) == []


def test_add_duplicate_rule(client, conn, acc):
    add_rule(conn, "swiggy", acc["Dining Out"])
    resp = client.post("/rules", data={"keyword": "SWIGGY", "account_id": acc["Groceries"]})
    assert resp.status_code == 400 and "already a rule" in resp.get_data(as_text=True)


def test_unknown_account_id(client, conn):
    resp = client.post("/rules", data={"keyword": "haircut", "account_id": "999"})
    assert resp.status_code == 400 and list_rules(conn) == []


def test_delete_rule(client, conn, acc):
    rid = add_rule(conn, "haircut", acc["Other Expenses"])
    assert f'action="/rules/{rid}/delete"' in client.get("/rules").get_data(as_text=True)
    resp = client.post(f"/rules/{rid}/delete")
    assert resp.status_code == 303 and list_rules(conn) == []


def test_delete_missing_rule_is_404(client):
    assert client.post("/rules/999/delete").status_code == 404


def test_delete_needs_post(client, conn, acc):
    rid = add_rule(conn, "haircut", acc["Other Expenses"])
    assert client.get(f"/rules/{rid}/delete").status_code == 405


def test_seed_button_adds_the_tracker_accounts_once(client, conn):
    names = lambda: {r["name"] for r in conn.execute("SELECT name FROM accounts")}  # noqa: E731
    assert "Gift Card" not in names()
    client.post("/rules/seed")
    assert {"Gifts Received", "Gift Card"} <= names()
    assert "Added the starter accounts Gifts Received and Gift Card" in client.get("/rules").get_data(as_text=True)
    client.post("/rules/seed")
    assert "Added the starter account" not in client.get("/rules").get_data(as_text=True)


def test_seed_button(client, conn):
    resp = client.post("/rules/seed")
    assert resp.status_code == 303
    total = sum(len(k) for rules in (STARTER_RULES, STARTER_INCOME_RULES) for k in rules.values())
    assert len(list_rules(conn)) == total  # the button also adds Gifts Received, so the gift rules land
    assert f"Added {total} starter rules" in client.get("/rules").get_data(as_text=True)
    client.post("/rules/seed")
    assert "already here" in client.get("/rules").get_data(as_text=True)
