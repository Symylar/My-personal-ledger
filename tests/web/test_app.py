import sqlite3

import pytest

from ledger.web import create_app
from ledger.web.db import get_conn
from ledger.web.filters import money


def test_home_page_renders(client):
    resp = client.get("/")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert "<title>Dashboard · Ledger</title>" in html
    assert 'aria-current="page"' in html
    assert "Quick add an expense" in html and "Spent in" in html and "No entries yet" in html


def test_stylesheet_is_served(client):
    resp = client.get("/static/app.css")
    assert resp.status_code == 200 and b"--accent" in resp.data


def test_unknown_page_is_404(client):
    assert client.get("/nope").status_code == 404


def test_missing_ledger_shows_instructions(tmp_path):
    app = create_app({"TESTING": True, "DATABASE": str(tmp_path / "none.sqlite3"), "SECRET_KEY": "x"})
    resp = app.test_client().get("/")
    assert resp.status_code == 503
    html = resp.get_data(as_text=True)
    assert "No ledger yet" in html and "init-db --seed" in html
    assert not (tmp_path / "none.sqlite3").exists()  # never created by browsing


def test_database_from_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("LEDGER_DB", str(tmp_path / "env.sqlite3"))
    app = create_app({"SECRET_KEY": "x"})
    assert app.config["DATABASE"] == str((tmp_path / "env.sqlite3").resolve())


def test_one_connection_per_request_closed_afterwards(app):
    with app.app_context():
        conn = get_conn()
        assert get_conn() is conn  # reused within the request
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    with pytest.raises(sqlite3.ProgrammingError):
        conn.execute("SELECT 1")  # closed at teardown


def test_secret_key_created_once_and_reused(tmp_path):
    db = tmp_path / "ledger.sqlite3"
    first = create_app({"DATABASE": str(db)}).config["SECRET_KEY"]
    second = create_app({"DATABASE": str(db)}).config["SECRET_KEY"]
    assert len(first) == 64 and first == second
    assert (tmp_path / "ledger.secret_key").exists()


def test_init_db_command(tmp_path):
    db = tmp_path / "new.sqlite3"
    app = create_app({"DATABASE": str(db), "SECRET_KEY": "x"})
    runner = app.test_cli_runner()
    result = runner.invoke(args=["init-db", "--seed"])
    assert result.exit_code == 0
    assert "Ledger ready" in result.output and "Added 20 starter accounts" in result.output
    assert "Added tracker accounts: Gifts Received, Gift Card" in result.output
    assert "receives income into Checking" in result.output
    again = runner.invoke(args=["init-db", "--seed"])
    assert again.exit_code == 0 and "Added 0 starter accounts" in again.output
    assert "tracker accounts" not in again.output


def test_money_filter():
    assert money(123456789) == "₹12,34,567.89"  # rupee sign, Indian grouping
    assert money(10000000) == "₹1,00,000.00"
    assert money(-5) == "-₹0.05"
