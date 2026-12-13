"""Sign in, sign out and the session cookie (DESIGN.md §11, slice 37)."""

import pytest

from ledger.db import connect


def _without_token(html):
    import re

    return re.sub(r'name="csrf_token" value="[^"]*"', "", html)


def sign_in(client, username, password, **extra):
    return client.post("/login", data={"username": username, "password": password, **extra})


def test_login_page_has_header_fields_and_button(anon, user_id):
    resp = anon.get("/login")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert "<h1 id=\"login-heading\">Aspire Personal Finance</h1>" in html
    assert 'name="username"' in html and 'type="text"' in html
    assert 'name="password" type="password"' in html
    assert '<button type="submit" class="btn login-button">Sign in</button>' in html
    assert 'href="/static/app.css"' in html  # the app's own styles
    assert 'class="site-header"' not in html  # no navigation before signing in
    assert "ledger user add" not in html  # a user exists


def test_login_page_says_how_to_add_the_first_user(anon, db_path):
    conn = connect(str(db_path))
    conn.execute("DELETE FROM users")
    conn.commit()
    conn.close()
    html = anon.get("/login").get_data(as_text=True)
    assert "No users yet" in html and "ledger user add USERNAME" in html


def test_sign_in_success_sets_session_and_redirects(anon, user_id, password):
    resp = sign_in(anon, "tester", password)
    assert resp.status_code == 303 and resp.headers["Location"] == "/"
    with anon.session_transaction() as s:
        assert s["user_id"] == user_id
        assert password not in str(dict(s))


def test_sign_in_ignores_username_case(anon, user_id, password):
    assert sign_in(anon, "TESTER", password).status_code == 303


def test_wrong_password_shows_the_generic_message(anon, user_id, password):
    resp = sign_in(anon, "tester", password + "x")
    assert resp.status_code == 401
    html = resp.get_data(as_text=True)
    assert "Incorrect username or password." in html
    assert 'value="tester"' in html  # name kept
    assert password not in html
    with anon.session_transaction() as s:
        assert "user_id" not in s


def test_unknown_user_shows_the_same_message(anon, user_id, password):
    wrong_pw = sign_in(anon, "tester", password + "x").get_data(as_text=True)
    unknown = sign_in(anon, "nobody", password)
    assert unknown.status_code == 401
    html = unknown.get_data(as_text=True)
    assert "Incorrect username or password." in html
    # Nothing else differs except the echoed name.
    assert _without_token(html).replace('value="nobody"', "") == _without_token(wrong_pw).replace('value="tester"', "")
    with anon.session_transaction() as s:
        assert "user_id" not in s


@pytest.mark.parametrize("data", [{}, {"username": "tester"}, {"password": "x" * 10}])
def test_missing_fields_fail_generically(anon, user_id, data):
    resp = anon.post("/login", data=data)
    assert resp.status_code == 401 and "Incorrect username or password." in resp.get_data(as_text=True)


def test_sign_in_follows_a_local_next(anon, user_id, password):
    resp = sign_in(anon, "tester", password, next="/spending?month=2026-11")
    assert resp.headers["Location"] == "/spending?month=2026-11"


@pytest.mark.parametrize("target", ["https://evil.example/", "//evil.example/x", "/\\evil.example", "javascript:alert(1)", "relative"])
def test_sign_in_ignores_an_outside_next(anon, user_id, password, target):
    resp = sign_in(anon, "tester", password, next=target)
    assert resp.headers["Location"] == "/"


def test_login_page_keeps_next_in_the_form(anon, user_id):
    html = anon.get("/login?next=/rules").get_data(as_text=True)
    assert '<input type="hidden" name="next" value="/rules">' in html
    assert 'name="next"' not in anon.get("/login?next=//evil.example").get_data(as_text=True)


def test_signed_in_user_visiting_login_goes_home(anon, user_id, password):
    sign_in(anon, "tester", password)
    resp = anon.get("/login")
    assert resp.status_code == 302 and resp.headers["Location"] == "/"


def test_session_is_fresh_after_sign_in(anon, user_id, password):
    with anon.session_transaction() as s:
        s["leftover"] = "from before"
    sign_in(anon, "tester", password)
    with anon.session_transaction() as s:
        assert "leftover" not in s


def test_sign_out_clears_the_session(anon, user_id, password):
    sign_in(anon, "tester", password)
    resp = anon.post("/logout")
    assert resp.status_code == 303 and resp.headers["Location"] == "/login"
    with anon.session_transaction() as s:
        assert "user_id" not in s
    assert "You&#39;re signed out." in anon.get("/login").get_data(as_text=True)


def test_sign_out_is_post_only(client):
    assert client.get("/logout").status_code == 405


def test_deleted_user_session_is_dropped(anon, db_path, user_id, password):
    sign_in(anon, "tester", password)
    conn = connect(str(db_path))
    conn.execute("DELETE FROM users")
    conn.commit()
    conn.close()
    assert anon.get("/login").status_code == 200  # not treated as signed in
    with anon.session_transaction() as s:
        assert "user_id" not in s


def test_session_cookie_is_httponly_and_samesite_lax(anon, user_id, password):
    resp = sign_in(anon, "tester", password)
    cookie = resp.headers["Set-Cookie"]
    assert "HttpOnly" in cookie and "SameSite=Lax" in cookie
    assert "Expires" not in cookie  # ends with the browser


def test_session_config(app):
    assert app.config["SESSION_COOKIE_HTTPONLY"] is True
    assert app.config["SESSION_COOKIE_SAMESITE"] == "Lax"


# --- CSRF stays on -----------------------------------------------------------------

@pytest.fixture
def csrf_app(db_path):
    from ledger.web import create_app

    return create_app({"TESTING": True, "DATABASE": str(db_path), "SECRET_KEY": "test"})


def test_login_form_carries_a_csrf_token(csrf_app, user_id):
    html = csrf_app.test_client().get("/login").get_data(as_text=True)
    assert 'name="csrf_token" value="' in html


def test_login_without_csrf_token_is_refused(csrf_app, user_id, password):
    client = csrf_app.test_client()
    resp = sign_in(client, "tester", password)
    assert resp.status_code == 400
    with client.session_transaction() as s:
        assert "user_id" not in s


def test_login_with_csrf_token_works(csrf_app, user_id, password):
    import re

    client = csrf_app.test_client()
    html = client.get("/login").get_data(as_text=True)
    token = re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)
    resp = sign_in(client, "tester", password, csrf_token=token)
    assert resp.status_code == 303


def test_logout_without_csrf_token_is_refused(csrf_app, user_id):
    client = csrf_app.test_client()
    with client.session_transaction() as s:
        s["user_id"] = user_id
    assert client.post("/logout").status_code == 400
    with client.session_transaction() as s:
        assert s["user_id"] == user_id


# --- every page needs a session (slice 38) ---------------------------------------------

PAGES = ["/", "/spending", "/spending/history", "/rules", "/settings", "/accounts", "/entries",
         "/entries/new", "/reports/trial-balance", "/no-such-page"]


@pytest.mark.parametrize("path", PAGES)
def test_protected_pages_redirect_to_login(anon, path):
    resp = anon.get(path)
    assert resp.status_code == 302
    assert resp.headers["Location"].startswith("/login?next=")


@pytest.mark.parametrize("path", PAGES[:-1])
def test_signed_in_pages_load(client, path):
    assert client.get(path).status_code == 200


def test_redirect_remembers_the_page_and_query(anon):
    resp = anon.get("/spending?month=2026-11")
    assert resp.headers["Location"] == "/login?next=/spending?month%3D2026-11"


@pytest.mark.parametrize(
    "path, data",
    [("/quick-add", {"text": "uber 230 cash"}), ("/accounts", {"name": "X", "type": "asset"}),
     ("/settings", {"default_paid_from": ""}), ("/rules", {"keyword": "x", "account_id": "1"})],
)
def test_posts_without_a_session_change_nothing(anon, db_path, path, data):
    before = _counts(db_path)
    resp = anon.post(path, data=data)
    assert resp.status_code == 302 and resp.headers["Location"] == "/login"
    assert _counts(db_path) == before


def _counts(db_path):
    conn = connect(str(db_path))
    try:
        return tuple(conn.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in ("accounts", "journal_entries"))
    finally:
        conn.close()


def test_sign_in_then_reach_the_page_you_wanted(anon, password):
    first = anon.get("/rules")
    login_url = first.headers["Location"]
    html = anon.get(login_url).get_data(as_text=True)
    assert '<input type="hidden" name="next" value="/rules">' in html
    resp = sign_in(anon, "tester", password, next="/rules")
    assert resp.headers["Location"] == "/rules"
    assert anon.get("/rules").status_code == 200


def test_after_sign_out_pages_redirect_again(client):
    assert client.get("/").status_code == 200
    client.post("/logout")
    assert client.get("/").status_code == 302


def test_stylesheet_is_open(anon):
    assert anon.get("/static/app.css").status_code == 200


def test_nav_has_sign_out_and_the_user(client):
    html = client.get("/").get_data(as_text=True)
    nav = html[html.index('<nav class="nav"'):html.index("</nav>")]
    assert '<form method="post" action="/logout" class="nav-signout">' in nav
    assert '<button type="submit" class="link-button">Sign out</button>' in nav
    assert 'class="small muted nav-user">tester<' in nav


def test_missing_ledger_still_explains_itself(tmp_path):
    from ledger.web import create_app

    app = create_app({"TESTING": True, "DATABASE": str(tmp_path / "none.sqlite3"), "SECRET_KEY": "x"})
    assert app.test_client().get("/").status_code == 503
