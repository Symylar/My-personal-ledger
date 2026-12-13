"""One SQLite connection per request, closed when the request ends."""

import sqlite3
from pathlib import Path

from flask import Flask, current_app, g, render_template

from ledger.db import connect


class LedgerMissing(Exception):
    """The configured ledger file does not exist yet."""


def get_conn() -> sqlite3.Connection:
    if "conn" not in g:
        path = current_app.config["DATABASE"]
        if not Path(path).exists():
            raise LedgerMissing(path)
        g.conn = connect(path)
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
