import sqlite3

import pytest
from flask import Blueprint

from ledger.errors import (
    AccountNotFoundError,
    AlreadyReversedError,
    EntryNotFoundError,
    EntryNotPostedError,
    InvalidAmountError,
    InvalidEntryError,
    PostedEntryImmutableError,
    UnbalancedEntryError,
)
from ledger.web import create_app
from ledger.web.errors import status_for


@pytest.mark.parametrize(
    "err, status",
    [
        (EntryNotFoundError("x"), 404),
        (AccountNotFoundError("x"), 404),
        (PostedEntryImmutableError("x"), 409),
        (EntryNotPostedError("x"), 409),
        (AlreadyReversedError("x"), 409),
        (InvalidAmountError("x"), 400),
        (InvalidEntryError("x"), 400),
        (UnbalancedEntryError(1, 2), 400),
    ],
)
def test_status_for_each_error(err, status):
    assert status_for(err) == status


def _app_raising(db_path, exc, csrf=False):
    app = create_app({"TESTING": True, "DATABASE": str(db_path), "SECRET_KEY": "t",
                      "WTF_CSRF_ENABLED": csrf})
    bp = Blueprint("boom", __name__)

    @bp.get("/boom")
    def boom():
        raise exc

    @bp.get("/form")
    def form():
        from flask_wtf.csrf import generate_csrf

        return generate_csrf()

    @bp.post("/submit")
    def submit():
        return "ok"

    app.register_blueprint(bp)
    return app


def _signed_in(app, user_id):
    client = app.test_client()
    with client.session_transaction() as s:
        s["user_id"] = user_id
    return client


def test_ledger_errors_render_an_error_page(db_path, user_id):
    app = _app_raising(db_path, AlreadyReversedError("entry #3 was already reversed by #4"))
    resp = _signed_in(app, user_id).get("/boom")
    assert resp.status_code == 409
    assert "entry #3 was already reversed by #4" in resp.get_data(as_text=True)


def test_integrity_error_is_409_and_logged(db_path, user_id, caplog):
    app = _app_raising(db_path, sqlite3.IntegrityError("posted entries cannot be changed"))
    resp = _signed_in(app, user_id).get("/boom")
    assert resp.status_code == 409
    assert "refused this change" in resp.get_data(as_text=True)
    assert "Database rule blocked" in caplog.text


def test_404_page(client):
    resp = client.get("/no-such-page")
    assert resp.status_code == 404 and "Not found" in resp.get_data(as_text=True)


def test_csrf_blocks_post_without_token(db_path):
    client = _app_raising(db_path, None, csrf=True).test_client()
    resp = client.post("/submit", data={"x": "1"})
    assert resp.status_code == 400
    assert "Form expired" in resp.get_data(as_text=True)


def test_csrf_allows_post_with_token(db_path, user_id):
    client = _signed_in(_app_raising(db_path, None, csrf=True), user_id)
    token = client.get("/form").get_data(as_text=True)  # as a browser would
    resp = client.post("/submit", data={"csrf_token": token})
    assert resp.status_code == 200
