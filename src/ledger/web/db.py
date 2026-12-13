"""One SQLite connection per request, closed when the request ends."""

import sqlite3
from pathlib import Path

from flask import Flask, current_app, g, render_template

from ledger.auth import init_auth_schema
from ledger.db import connect
from ledger.expenses import init_expense_schema


class LedgerMissing(Exception):
    """The configured ledger file does not exist yet."""


def get_conn() -> sqlite3.Connection:
    if "conn" not in g:
        path = current_app.config["DATABASE"]
        if not Path(path).exists():
            raise LedgerMissing(path)
        g.conn = connect(path)
        if not current_app.extensions.get("expense_schema_ready"):
            # Existing ledgers get the tracker's and login's tables on first use.
            init_expense_schema(g.conn)
            init_auth_schema(g.conn)  # and the users table (§11)
            current_app.extensions["expense_schema_ready"] = True
    return g.conn


def close_conn(_exc: BaseException | None = None) -> None:
    conn = g.pop("conn", None)
    if conn is not None:
        conn.close()


def init_app(app: Flask) -> None:
    app.teardown_appcontext(close_conn)

    @app.errorhandler(LedgerMissing)
    def ledger_missing(err: LedgerMissing):
        return render_template("ledger_missing.html", path=str(err)), 503
