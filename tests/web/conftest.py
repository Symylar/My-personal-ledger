import secrets

import pytest

from ledger.auth import init_auth_schema
from ledger.auth.users import create_user
from ledger.db import connect, init_schema
from ledger.seed import seed_chart_of_accounts
from ledger.web import create_app

TEST_USER = "tester"


@pytest.fixture
def password():
    """Made up at run time, so no real credential is ever committed."""
    return secrets.token_urlsafe(16)


@pytest.fixture
def db_path(tmp_path, password):
    path = tmp_path / "ledger.sqlite3"
    conn = connect(str(path))
    init_schema(conn)
    seed_chart_of_accounts(conn)
    init_auth_schema(conn)
    create_user(conn, TEST_USER, password)
    conn.close()
    return path


@pytest.fixture
def user_id(db_path):
    conn = connect(str(db_path))
    try:
        return conn.execute("SELECT id FROM users WHERE username = ?", (TEST_USER,)).fetchone()[0]
    finally:
        conn.close()


@pytest.fixture
def app(db_path):
    return create_app(
        {"TESTING": True, "DATABASE": str(db_path), "SECRET_KEY": "test", "WTF_CSRF_ENABLED": False}
    )


@pytest.fixture
def anon(app):
    """A browser that hasn't signed in."""
    return app.test_client()


@pytest.fixture
def client(app, user_id):
    """A browser signed in as the test user (D108); the login tests use the real form."""
    c = app.test_client()
    with c.session_transaction() as s:
        s["user_id"] = user_id
    return c
