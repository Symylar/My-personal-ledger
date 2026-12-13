import pytest

from ledger.db import connect, init_schema, transaction


def test_connect_enables_foreign_keys(conn):
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1


def test_rows_are_readable_by_column_name(conn):
    row = conn.execute("SELECT 1 AS one").fetchone()
    assert row["one"] == 1


def test_schema_can_be_applied_twice(conn):
    init_schema(conn)  # the fixture already applied it once


def test_file_database_works(tmp_path):
    path = tmp_path / "ledger.sqlite3"
    c = connect(str(path))
    init_schema(c)
    c.close()
    assert path.exists()


def test_transaction_commits_on_success(conn):
    conn.execute("CREATE TABLE t (x INTEGER)")
    with transaction(conn):
        conn.execute("INSERT INTO t VALUES (1)")
    assert conn.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 1


def test_transaction_rolls_back_on_error(conn):
    conn.execute("CREATE TABLE t (x INTEGER)")
    with pytest.raises(RuntimeError):
        with transaction(conn):
            conn.execute("INSERT INTO t VALUES (1)")
            raise RuntimeError("boom")
    assert conn.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 0


def test_nested_transaction_joins_outer(conn):
    conn.execute("CREATE TABLE t (x INTEGER)")
    with pytest.raises(RuntimeError):
        with transaction(conn):
            with transaction(conn):
                conn.execute("INSERT INTO t VALUES (1)")
            raise RuntimeError("outer fails after inner finished")
    assert conn.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 0
