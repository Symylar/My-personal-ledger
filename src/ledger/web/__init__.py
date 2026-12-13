"""Local web UI for the ledger (Flask, server-rendered).

Routes stay thin: read the request, call one library function, render.
The web layer never writes SQL, so every ledger rule applies here too.
"""

import os
import secrets
from pathlib import Path

import click
from flask import Flask
from flask_wtf.csrf import CSRFProtect

from ledger.db import DEFAULT_DB
from ledger.web import db as web_db
from ledger.web.errors import register_error_handlers
from ledger.web.filters import register_filters

csrf = CSRFProtect()


def _secret_key_for(database: str) -> str:
    """Load the secret key kept next to the ledger file, creating it on first run."""
    key_file = Path(database).with_suffix(".secret_key")
    if key_file.exists():
        return key_file.read_text(encoding="utf-8").strip()
    key = secrets.token_hex(32)
    key_file.write_text(key, encoding="utf-8")
    return key


def create_app(config: dict | None = None) -> Flask:
    app = Flask(__name__)
    app.config["DATABASE"] = os.environ.get("LEDGER_DB", DEFAULT_DB)
    # Session cookie: not readable by scripts, not sent on cross-site posts.
    # It's signed with the secret key file and ends when the browser closes.
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    if config:
        app.config.update(config)
    app.config["DATABASE"] = str(Path(app.config["DATABASE"]).resolve())
    if not app.config.get("SECRET_KEY"):
        app.config["SECRET_KEY"] = _secret_key_for(app.config["DATABASE"])

    csrf.init_app(app)  # every POST needs a valid token
    web_db.init_app(app)
    register_filters(app)
    register_error_handlers(app)

    from ledger.web.routes import accounts, auth, dashboard, entries, quickadd, reports, rules, settings, spending

    app.register_blueprint(auth.bp)
    app.register_blueprint(dashboard.bp)
    app.register_blueprint(accounts.bp)
    app.register_blueprint(entries.bp)
    app.register_blueprint(reports.bp)
    app.register_blueprint(rules.bp)
    app.register_blueprint(settings.bp)
    app.register_blueprint(quickadd.bp)
    app.register_blueprint(spending.bp)

    @app.cli.command("init-db")
    @click.option("--seed", is_flag=True, help="Add the starter chart of accounts.")
    def init_db_command(seed: bool) -> None:
        """Create the ledger file (safe to run again)."""
        from ledger.auth import init_auth_schema
        from ledger.db import connect, init_schema
        from ledger.expenses import init_expense_schema
        from ledger.expenses.rules import seed_keyword_rules
        from ledger.expenses.settings import seed_default_paid_from, seed_default_received_into
        from ledger.expenses.starter import seed_tracker_accounts
        from ledger.seed import seed_chart_of_accounts

        conn = connect(app.config["DATABASE"])
        try:
            init_schema(conn)
            init_expense_schema(conn)
            init_auth_schema(conn)
            click.echo(f"Ledger ready at {app.config['DATABASE']}")
            if seed:
                click.echo(f"Added {seed_chart_of_accounts(conn)} starter accounts")
                tracker = seed_tracker_accounts(conn)
                if tracker:
                    click.echo(f"Added tracker accounts: {', '.join(tracker)}")
                click.echo(f"Added {seed_keyword_rules(conn)} starter keyword rules")
                if seed_default_paid_from(conn):
                    click.echo("Quick add pays from Checking by default")
                if seed_default_received_into(conn):
                    click.echo("Quick add receives income into Checking by default")
        finally:
            conn.close()

    return app
