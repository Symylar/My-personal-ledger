from ledger.db import connect


def _names(db_path):
    conn = connect(str(db_path))
    try:
        return [r[0] for r in conn.execute("SELECT name FROM accounts ORDER BY name")]
    finally:
        conn.close()


def test_accounts_page_lists_accounts_with_balances(client):
    resp = client.get("/accounts")
    html = resp.get_data(as_text=True)
    assert resp.status_code == 200
    assert "Checking" in html and "Opening Balance" in html and "0.00" in html
    assert 'name="csrf_token"' in html


def test_filter_by_type(client):
    html = client.get("/accounts?type=liability").get_data(as_text=True)
    assert "Credit Card" in html and "Groceries" not in html


def test_unknown_type_filter_is_400(client):
    assert client.get("/accounts?type=revenue").status_code == 400


def test_create_account(client, db_path):
    resp = client.post("/accounts", data={"name": "Pet Care", "type": "expense"})
    assert resp.status_code == 303 and resp.headers["Location"].endswith("/accounts")
    assert "Pet Care" in _names(db_path)
    page = client.get("/accounts").get_data(as_text=True)
    assert "Created account Pet Care (expense)." in page


def test_duplicate_name_shows_error_and_keeps_values(client, db_path):
    before = _names(db_path)
    resp = client.post("/accounts", data={"name": "groceries", "type": "expense"})
    html = resp.get_data(as_text=True)
    assert resp.status_code == 400
    assert "already exists" in html and 'value="groceries"' in html
    assert _names(db_path) == before


def test_invalid_type_shows_error(client, db_path):
    resp = client.post("/accounts", data={"name": "Bonus", "type": "revenue"})
    assert resp.status_code == 400
    assert "unknown account type" in resp.get_data(as_text=True)
    assert "Bonus" not in _names(db_path)


def test_empty_name_shows_error(client):
    resp = client.post("/accounts", data={"name": "  ", "type": "asset"})
    assert resp.status_code == 400 and "must not be empty" in resp.get_data(as_text=True)


def test_nav_marks_accounts_current(client):
    html = client.get("/accounts").get_data(as_text=True)
    assert 'href="/accounts" aria-current="page"' in html
    assert '<summary class="is-current">Books</summary>' in html  # under the Books menu
