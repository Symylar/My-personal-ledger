"""Users table and ledger.auth.users (DESIGN.md §11, slice 35)."""

import secrets
import sqlite3

import pytest

from ledger.auth import init_auth_schema
from ledger.auth.users import (
    InvalidUserError,
    UserNotFoundError,
    authenticate,
    count_users,
    create_user,
    get_user,
)


@pytest.fixture
def uconn(conn):
    init_auth_schema(conn)
    return conn


@pytest.fixture
def password():
    # Made up at run time: no real credential is ever committed.
    return secrets.token_urlsafe(16)


def stored_hash(conn, user_id):
    return conn.execute("SELECT password_hash FROM users WHERE id = ?", (user_id,)).fetchone()[0]


def test_schema_is_idempotent(uconn):
    init_auth_schema(uconn)
    init_auth_schema(uconn)
    assert count_users(uconn) == 0


def test_create_user_returns_id_and_record(uconn, password):
    uid = create_user(uconn, "  tester ", password)
    user = get_user(uconn, uid)
    assert user.username == "tester"
    assert user.created_at.endswith("Z") and "T" in user.created_at
    assert count_users(uconn) == 1


def test_stored_value_is_a_salted_hash_not_the_password(uconn, password):
    uid = create_user(uconn, "tester", password)
    h = stored_hash(uconn, uid)
    assert password not in h
    assert h.count("$") == 2
    method, salt, digest = h.split("$")
    assert method.startswith(("scrypt", "pbkdf2")) and salt and digest


def test_same_password_gives_different_hashes(uconn, password):
    a = create_user(uconn, "one", password)
    b = create_user(uconn, "two", password)
    assert stored_hash(uconn, a) != stored_hash(uconn, b)


def test_no_table_holds_the_plain_password(uconn, password):
    create_user(uconn, "tester", password)
    dump = "\n".join(uconn.iterdump())
    assert password not in dump


def test_authenticate_success(uconn, password):
    uid = create_user(uconn, "tester", password)
    user = authenticate(uconn, "tester", password)
    assert user is not None and user.id == uid


def test_authenticate_ignores_username_case_and_spaces(uconn, password):
    uid = create_user(uconn, "Tester", password)
    assert authenticate(uconn, " tESTER ", password).id == uid


def test_wrong_password_returns_none(uconn, password):
    create_user(uconn, "tester", password)
    assert authenticate(uconn, "tester", password + "x") is None
    assert authenticate(uconn, "tester", password.upper() + "!") is None
    assert authenticate(uconn, "tester", "") is None


def test_unknown_user_returns_none(uconn, password):
    create_user(uconn, "tester", password)
    assert authenticate(uconn, "nobody", password) is None


def test_unknown_user_still_checks_a_hash(uconn, password, monkeypatch):
    import ledger.auth.users as users

    calls = []
    real = users.check_password_hash
    monkeypatch.setattr(users, "check_password_hash", lambda h, p: calls.append(h) or real(h, p))
    assert authenticate(uconn, "nobody", password) is None
    assert len(calls) == 1


def test_authenticate_rejects_non_text(uconn, password):
    create_user(uconn, "tester", password)
    assert authenticate(uconn, None, password) is None
    assert authenticate(uconn, "tester", None) is None


def test_duplicate_username_ignoring_case_is_refused(uconn, password):
    create_user(uconn, "tester", password)
    with pytest.raises(InvalidUserError, match="already exists"):
        create_user(uconn, "TESTER", password)
    assert count_users(uconn) == 1


@pytest.mark.parametrize("name", ["", "   ", "has space", "semi;colon", "x" * 65, "ünïcode"])
def test_bad_usernames_are_refused(uconn, password, name):
    with pytest.raises(InvalidUserError):
        create_user(uconn, name, password)


@pytest.mark.parametrize("name", ["a", "first.last", "a_b-c", "me@home", "x" * 64])
def test_good_usernames(uconn, password, name):
    assert get_user(uconn, create_user(uconn, name, password)).username == name


def test_short_password_is_refused_without_echoing_it(uconn):
    with pytest.raises(InvalidUserError) as err:
        create_user(uconn, "tester", "abc1234")
    assert "abc1234" not in str(err.value)
    assert "8 characters" in str(err.value)
    assert count_users(uconn) == 0


def test_eight_character_password_is_accepted(uconn):
    create_user(uconn, "tester", secrets.token_hex(4))  # 8 characters


def test_get_user_unknown_id(uconn):
    with pytest.raises(UserNotFoundError):
        get_user(uconn, 99)


# --- database backstop: raw SQL ------------------------------------------------

def test_db_refuses_plain_text_password(uconn):
    with pytest.raises(sqlite3.IntegrityError):
        uconn.execute("INSERT INTO users (username, password_hash) VALUES ('raw', 'hunter2hunter2')")


def test_db_refuses_case_insensitive_duplicate(uconn, password):
    create_user(uconn, "tester", password)
    from werkzeug.security import generate_password_hash

    with pytest.raises(sqlite3.IntegrityError):
        uconn.execute(
            "INSERT INTO users (username, password_hash) VALUES ('TeStEr', ?)",
            (generate_password_hash(password),),
        )


@pytest.mark.parametrize("name", ["", "with space", "x" * 65])
def test_db_refuses_bad_username(uconn, password, name):
    from werkzeug.security import generate_password_hash

    with pytest.raises(sqlite3.IntegrityError):
        uconn.execute(
            "INSERT INTO users (username, password_hash) VALUES (?, ?)",
            (name, generate_password_hash(password)),
        )
