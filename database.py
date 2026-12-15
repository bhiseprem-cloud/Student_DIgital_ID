"""Small SQLite helper with automatic table initialization."""
import sqlite3
from contextlib import contextmanager


@contextmanager
def get_db(path):
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def init_db(path):
    with get_db(path) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS students (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            digital_id TEXT NOT NULL UNIQUE,
            full_name TEXT NOT NULL,
            student_id TEXT NOT NULL UNIQUE,
            college_name TEXT NOT NULL,
            department TEXT NOT NULL,
            course TEXT NOT NULL,
            academic_year TEXT NOT NULL,
            identity_hash TEXT NOT NULL,
            status TEXT NOT NULL CHECK(status IN ('pending','verified','rejected','revoked')),
            transaction_hash TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )""")
