"""Create users and check passwords. Hashing is werkzeug's (salted scrypt by default)."""

import re
import sqlite3
from dataclasses import dataclass
from functools import lru_cache

from werkzeug.security import check_password_hash, generate_password_hash

from ledger.db import transaction
from ledger.errors import LedgerError

USERNAME_MAX = 64
PASSWORD_MIN = 8
_USERNAME_RE = re.compile(r"[A-Za-z0-9._@-]+")


class InvalidUserError(LedgerError):
    """A username or password is not acceptable (empty, too short, taken)."""


class UserNotFoundError(LedgerError):
    """No user has the given id."""


@dataclass(frozen=True)
class User:
    id: int
    username: str
    created_at: str


def _row_to_user(row) -> User:
    return User(id=row["id"], username=row["username"], created_at=row["created_at"])


def clean_username(username: str) -> str:
    """Trim and check a username; raise InvalidUserError if it can't be used."""
    if not isinstance(username, str):
        raise InvalidUserError("username must be text")
    name = username.strip()
    if not name:
        raise InvalidUserError("username can't be empty")
    if len(name) > USERNAME_MAX:
        raise InvalidUserError(f"username can be at most {USERNAME_MAX} characters")
    if not _USERNAME_RE.fullmatch(name):
        raise InvalidUserError("username may use only letters, digits and . _ - @")
    return name


def check_password_rules(password: str) -> None:
    """Raise InvalidUserError if the password is too weak to accept. Never echoes it."""
    if not isinstance(password, str):
        raise InvalidUserError("password must be text")
    if len(password) < PASSWORD_MIN:
        raise InvalidUserError(f"password must be at least {PASSWORD_MIN} characters")


def create_user(conn: sqlite3.Connection, username: str, password: str) -> int:
    """Add a user, storing only a salted hash of the password. Returns the new id."""
    name = clean_username(username)
    check_password_rules(password)
    with transaction(conn):
        taken = conn.execute("SELECT 1 FROM users WHERE username = ?", (name,)).fetchone()
        if taken:
            raise InvalidUserError(f"a user named {name!r} already exists (names ignore case)")
        cur = conn.execute(
            "INSERT INTO users (username, password_hash) VALUES (?, ?)",
            (name, generate_password_hash(password)),
        )
    return cur.lastrowid


@lru_cache(maxsize=1)
def _dummy_hash() -> str:
    # A hash of nothing anyone can type, checked for unknown names so that
    # "no such user" takes about as long as "wrong password".
    return generate_password_hash("\x00 no user \x00")


def authenticate(conn: sqlite3.Connection, username: str, password: str) -> User | None:
    """Return the user if the name and password match, else None. Says nothing about which part failed."""
    if not isinstance(username, str) or not isinstance(password, str):
        return None
    row = conn.execute(
        "SELECT id, username, created_at, password_hash FROM users WHERE username = ?",
        (username.strip(),),
    ).fetchone()
    if row is None:
        check_password_hash(_dummy_hash(), password)
        return None
    if not check_password_hash(row["password_hash"], password):
        return None
    return _row_to_user(row)


def get_user(conn: sqlite3.Connection, user_id: int) -> User:
    row = conn.execute("SELECT id, username, created_at FROM users WHERE id = ?", (user_id,)).fetchone()
    if row is None:
        raise UserNotFoundError(f"no user with id {user_id}")
    return _row_to_user(row)


def count_users(conn: sqlite3.Connection) -> int:
    return conn.execute("SELECT count(*) FROM users").fetchone()[0]
