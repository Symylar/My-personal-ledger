"""Quick add on the dashboard: post, one-click reverse, and the unknown-category flow."""

from datetime import date
from html import unescape

import pytest

import ledger.entries
from ledger.db import connect
from ledger.entries import get_entry, list_entries
from ledger.expenses.rules import add_rule, rules_map, seed_keyword_rules
from ledger.expenses.settings import set_default_paid_from
from ledger.reports import account_balance

TODAY = date(2026, 12, 13)


@pytest.fixture(autouse=True)
def pinned_today(monkeypatch):
    monkeypatch.setattr(ledger.entries, "_today", lambda: TODAY)


@pytest.fixture
def conn(db_path, client):
    client.get("/")  # adds the expense tables
    c = connect(str(db_path))
    yield c
    c.close()


@pytest.fixture
def acc(conn):
    seed_keyword_rules(conn)
    ids = {r["name"]: r["id"] for r in conn.execute("SELECT id, name FROM accounts")}
    set_default_paid_from(conn, ids["Checking"])
    return ids


def entry_count(conn):
    return conn.execute("SELECT COUNT(*) FROM journal_entries").fetchone()[0]


def test_dashboard_has_the_quick_add_box(client):
    html = client.get("/").get_data(as_text=True)
    assert 'action="/quick-add"' in html and 'name="text"' in html and "autofocus" in html


# --- a keyword matches: posted straight away -----------------------------------------------

def test_matching_sentence_posts_and_shows_what_was_posted(client, conn, acc):
    resp = client.post("/quick-add", data={"text": "uber 230 cash"})
    assert resp.status_code == 303
    (entry,) = list_entries(conn)
    assert resp.headers["Location"].endswith(f"/?posted={entry.id}")
    e = get_entry(conn, entry.id)
    assert e.is_posted and e.description == "Uber" and e.entry_date == "2026-12-13"
    assert account_balance(conn, acc["Transport"]) == 23000 and account_balance(conn, acc["Cash"]) == -23000

    html = client.get(resp.headers["Location"]).get_data(as_text=True)
    card = html[html.index('class="posted-card"'):]
    assert "Posted" in card and "₹230.00" in card and "Transport" in card and "Cash" in card
    assert f'action="/quick-add/{entry.id}/reverse"' in card


def test_default_paid_from_is_used(client, conn, acc):
    client.post("/quick-add", data={"text": "spent 500 on dinner"})
    assert account_balance(conn, acc["Dining Out"]) == 50000
    assert account_balance(conn, acc["Checking"]) == -50000


def test_indian_grouping_and_date_words(client, conn, acc):
    client.post("/quick-add", data={"text": "rent 1,00,000 yesterday upi"})
    (entry,) = list_entries(conn)
    assert entry.entry_date == "2026-12-12" and entry.total_debit == 10000000


def test_one_click_reverse(client, conn, acc):
    client.post("/quick-add", data={"text": "uber 230 cash"})
    (entry,) = list_entries(conn)
    resp = client.post(f"/quick-add/{entry.id}/reverse")
    assert resp.status_code == 303 and resp.headers["Location"].endswith("/")
    original = get_entry(conn, entry.id)
    reversal = get_entry(conn, original.reversed_by_entry_id)
    assert reversal.entry_date == "2026-12-13" and reversal.reverses_entry_id == entry.id
    assert account_balance(conn, acc["Transport"]) == 0 and account_balance(conn, acc["Cash"]) == 0
    assert "dated today" in client.get("/").get_data(as_text=True)


def test_reversed_card_has_no_reverse_button(client, conn, acc):
    client.post("/quick-add", data={"text": "uber 230 cash"})
    (entry,) = list_entries(conn)
    client.post(f"/quick-add/{entry.id}/reverse")
    html = client.get(f"/?posted={entry.id}").get_data(as_text=True)
    card = html[html.index('class="posted-card"'):]
    assert "Reversed" in card and f"/quick-add/{entry.id}/reverse" not in card


def test_reverse_twice_is_refused_politely(client, conn, acc):
    client.post("/quick-add", data={"text": "uber 230 cash"})
    (entry,) = list_entries(conn)
    client.post(f"/quick-add/{entry.id}/reverse")
    resp = client.post(f"/quick-add/{entry.id}/reverse")
    assert resp.status_code == 303
    assert "already reversed" in unescape(client.get("/").get_data(as_text=True))
    assert entry_count(conn) == 2


def test_reverse_missing_entry_is_404(client, acc):
    assert client.post("/quick-add/999/reverse").status_code == 404


@pytest.mark.parametrize("value", ["abc", "999", ""])
def test_bad_posted_param_is_ignored(client, value):
    resp = client.get(f"/?posted={value}")
    assert resp.status_code == 200 and 'class="posted-card"' not in resp.get_data(as_text=True)


def test_draft_is_not_shown_as_posted(client, conn, acc):
    draft = ledger.entries.create_draft(conn, "2026-12-12", "Draft", [])
    assert 'class="posted-card"' not in client.get(f"/?posted={draft}").get_data(as_text=True)


# --- parse errors ----------------------------------------------------------------------------

@pytest.mark.parametrize(
    "text, message",
    [("dinner", "couldn't find an amount"), ("dinner 500 tea 20", "more than one amount"),
     ("dinner 500 2027-01-01", "in the future"), ("rent 1,00,00", "isn't a valid amount")],
)
def test_parse_error_keeps_the_text(client, conn, acc, text, message):
    resp = client.post("/quick-add", data={"text": text})
    html = unescape(resp.get_data(as_text=True))
    assert resp.status_code == 400 and message in html and f'value="{text}"' in html
    assert entry_count(conn) == 0


# --- nothing matches: ask for the category, then remember it -----------------------------------

def test_unknown_category_asks_income_or_expense_first(client, conn, acc):
    resp = client.post("/quick-add", data={"text": "300 haircut"})
    html = resp.get_data(as_text=True)
    assert resp.status_code == 200 and entry_count(conn) == 0
    assert "Is ₹300.00 for “Haircut” income or an expense?" in html
    assert 'name="kind" value="expense"' in html and 'name="kind" value="income"' in html
    assert 'action="/quick-add/confirm"' not in html  # the category comes next


def test_unknown_category_asks_and_posts_nothing(client, conn, acc):
    resp = client.post("/quick-add", data={"text": "300 haircut", "kind": "expense"})
    html = resp.get_data(as_text=True)
    assert resp.status_code == 200 and entry_count(conn) == 0
    assert "Which category is ₹300.00 for “Haircut”?" in html
    assert 'action="/quick-add/confirm"' in html
    assert 'name="keyword" value="haircut"' in html and 'name="remember" value="1" checked' in html
    assert f'<option value="{acc["Checking"]}" selected>' in html  # paid from: the default
    category = html[html.index('id="confirm-category"'):html.index("</select>", html.index('id="confirm-category"'))]
    assert "Other Expenses" in category and "Checking" not in category


def confirm_data(acc, **overrides):
    data = {"text": "300 haircut", "amount": "300.00", "date": "2026-12-13", "description": "Haircut",
            "category": acc["Other Expenses"], "paid_from": acc["Checking"], "keyword": "haircut",
            "remember": "1", "needs_category": "1"}
    data.update(overrides)
    return data


def test_confirm_posts_and_saves_the_rule(client, conn, acc):
    resp = client.post("/quick-add/confirm", data=confirm_data(acc))
    assert resp.status_code == 303
    (entry,) = list_entries(conn)
    assert resp.headers["Location"].endswith(f"/?posted={entry.id}")
    assert account_balance(conn, acc["Other Expenses"]) == 30000
    assert rules_map(conn)["haircut"] == acc["Other Expenses"]
    assert "Saved “haircut” as a keyword rule" in client.get(resp.headers["Location"]).get_data(as_text=True)
    # next time it's automatic
    resp = client.post("/quick-add", data={"text": "haircut 350"})
    assert resp.status_code == 303 and len(list_entries(conn)) == 2


def test_confirm_without_remembering(client, conn, acc):
    client.post("/quick-add/confirm", data=confirm_data(acc, remember=""))
    assert len(list_entries(conn)) == 1 and "haircut" not in rules_map(conn)


def test_confirm_can_change_amount_date_and_paid_from(client, conn, acc):
    client.post("/quick-add/confirm", data=confirm_data(acc, amount="1,00,000", date="2026-12-01",
                                                       paid_from=acc["Credit Card"], remember=""))
    (entry,) = list_entries(conn)
    assert entry.entry_date == "2026-12-01" and entry.total_debit == 10000000
    assert account_balance(conn, acc["Credit Card"]) == 10000000


@pytest.mark.parametrize(
    "overrides, message",
    [
        ({"category": ""}, "Choose a category"),
        ({"paid_from": ""}, "Choose where the money came from"),
        ({"keyword": ""}, "Type the keyword to remember"),
        ({"amount": "abc"}, "not a valid amount"),
        ({"amount": "0"}, "more than zero"),
        ({"date": "2026-12-14"}, "in the future"),
        ({"date": "nope"}, "not a valid date"),
        ({"keyword": "swiggy"}, "already a rule"),
        ({"keyword": "cash"}, "already means something"),
        ({"category": "CHECKING"}, "isn't an expense account"),
        ({"paid_from": "GROCERIES"}, "isn't an asset or liability"),
    ],
)
def test_confirm_errors_post_nothing_and_keep_your_choices(client, conn, acc, overrides, message):
    for key, value in overrides.items():
        if value in ("CHECKING", "GROCERIES"):
            overrides[key] = acc[value.title()]
    resp = client.post("/quick-add/confirm", data=confirm_data(acc, **overrides))
    html = unescape(resp.get_data(as_text=True))
    assert resp.status_code == 400 and message in html, html[html.find('role="alert"') - 200:][:600]
    assert entry_count(conn) == 0
    assert "haircut" not in rules_map(conn)
    assert 'action="/quick-add/confirm"' in html  # still asking


def test_category_known_but_no_paid_from_asks_only_that(client, conn, acc):
    set_default_paid_from(conn, None)
    resp = client.post("/quick-add", data={"text": "dinner 500"})
    html = resp.get_data(as_text=True)
    assert resp.status_code == 200 and entry_count(conn) == 0
    assert "Where did ₹500.00 come from?" in html
    assert f'<option value="{acc["Dining Out"]}" selected>' in html
    assert 'name="remember"' not in html  # nothing new to remember
    resp = client.post("/quick-add/confirm", data={
        "text": "dinner 500", "amount": "500.00", "date": "2026-12-13", "description": "Dinner",
        "category": acc["Dining Out"], "paid_from": acc["Cash"], "needs_paid_from": "1"})
    assert resp.status_code == 303 and account_balance(conn, acc["Cash"]) == -50000


def test_your_own_rule_is_used(client, conn, acc):
    add_rule(conn, "chai point", acc["Dining Out"])
    client.post("/quick-add", data={"text": "chai point 80 cash"})
    assert account_balance(conn, acc["Dining Out"]) == 8000


def test_quick_add_needs_csrf_when_enabled(db_path):
    from ledger.web import create_app

    app = create_app({"TESTING": True, "DATABASE": str(db_path), "SECRET_KEY": "test"})
    c = app.test_client()
    assert c.post("/quick-add", data={"text": "uber 230 cash"}).status_code == 400
    assert c.post("/quick-add/1/reverse").status_code == 400
