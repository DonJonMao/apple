"""A commit belongs to the outer scope. Nested operations use savepoints."""
import sqlite3
from contextlib import contextmanager
from functools import wraps
from uuid import uuid4


@contextmanager
def connection_transaction(conn: sqlite3.Connection, *, immediate: bool = False, recover: bool = True):
    """Own the transaction from entry or isolate just this call in a savepoint."""
    if not conn.in_transaction:
        try:
            if immediate and hasattr(conn, "begin_write"):
                conn.begin_write(recover=recover)
            else:
                conn.execute("BEGIN IMMEDIATE" if immediate else "BEGIN")
            yield conn
            conn.commit()
        except BaseException:
            # COMMIT itself can fail while the connection still holds the writer lock.
            conn.rollback()
            raise
        return

    token = "nested_" + uuid4().hex
    conn.execute(f"SAVEPOINT {token}")
    try:
        yield conn
        conn.execute(f"RELEASE SAVEPOINT {token}")
    except BaseException:
        if conn.in_transaction:  # Some SQLite errors abort the entire transaction.
            conn.execute(f"ROLLBACK TO SAVEPOINT {token}")
            conn.execute(f"RELEASE SAVEPOINT {token}")
        raise


def atomic_write(method):
    """Commit only work owned here. Nested public calls use a savepoint."""
    @wraps(method)
    def write(repo, *args, **kwargs):
        if not kwargs.get("commit", True):
            if not repo.conn.in_transaction:
                raise ValueError("commit=False requires a caller-owned transaction")
            return method(repo, *args, **kwargs)
        with repo.transaction(immediate=True):
            return method(repo, *args, **kwargs)

    return write
