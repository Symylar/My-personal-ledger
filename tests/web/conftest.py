import pytest

from ledger.db import connect, init_schema
from ledger.seed import seed_chart_of_accounts
from ledger.web import create_app


@pytest.fixture
def db_path(tmp_path):
    path = tmp_path / "ledger.sqlite3"
    conn = connect(str(path))
    init_schema(conn)
    seed_chart_of_accounts(conn)
    conn.close()
    return path


@pytest.fixture
def app(db_path):
    return create_app(
        {"TESTING": True, "DATABASE": str(db_path), "SECRET_KEY": "test", "WTF_CSRF_ENABLED": False}
    )


@pytest.fixture
def client(app):
    return app.test_client()
