"""Sign in and sign out (DESIGN.md §11.4). The session holds only the user id."""

from urllib.parse import urlsplit

from flask import Blueprint, flash, g, redirect, render_template, request, session, url_for

from ledger.auth.users import UserNotFoundError, authenticate, count_users, get_user
from ledger.web.db import get_conn

bp = Blueprint("auth", __name__)

FAILED = "Incorrect username or password."


@bp.before_app_request
def load_user() -> None:
    """Put the signed-in user (or None) on g. A deleted user's session is dropped."""
    g.user = None
    user_id = session.get("user_id")
    if user_id is None:
        return
    try:
        g.user = get_user(get_conn(), int(user_id))
    except (UserNotFoundError, TypeError, ValueError):
        session.clear()


# Pages anyone may see. Everything else needs a signed-in session (D107).
OPEN_ENDPOINTS = frozenset({"auth.login", "auth.login_submit", "auth.logout", "static"})


@bp.before_app_request
def require_login():
    """Send anyone not signed in to /login, remembering the page they wanted."""
    if g.user is not None or request.endpoint in OPEN_ENDPOINTS:
        return None
    get_conn()  # no ledger file yet: show how to create one (503), not a login form
    target = request.full_path.rstrip("?") if request.method == "GET" else None
    return redirect(url_for("auth.login", next=safe_next(target)))


def safe_next(target: str | None) -> str | None:
    """Only follow `next` to a path on this site: never another host or scheme."""
    if not target or "\\" in target:
        return None
    parts = urlsplit(target)
    if parts.scheme or parts.netloc or not target.startswith("/") or target.startswith("//"):
        return None
    return target


def _render(username: str = "", error: str | None = None, status: int = 200):
    return (
        render_template(
            "login.html",
            username=username,
            error=error,
            next=safe_next(request.values.get("next")),
            no_users=count_users(get_conn()) == 0,
        ),
        status,
    )


@bp.get("/login")
def login():
    if g.user is not None:
        return redirect(safe_next(request.args.get("next")) or url_for("dashboard.index"))
    return _render()


@bp.post("/login")
def login_submit():
    username = request.form.get("username", "")
    password = request.form.get("password", "")
    user = authenticate(get_conn(), username, password)
    if user is None:
        # Same message whether the name or the password was wrong (D104).
        return _render(username.strip(), FAILED, 401)
    session.clear()  # a fresh session on every sign-in
    session["user_id"] = user.id
    return redirect(safe_next(request.form.get("next")) or url_for("dashboard.index"), code=303)


@bp.post("/logout")
def logout():
    session.clear()
    flash("You're signed out.", "success")
    return redirect(url_for("auth.login"), code=303)
