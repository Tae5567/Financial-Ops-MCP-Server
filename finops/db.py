#Database connection helpers
import sqlite3
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DB_PATH = PROJECT_ROOT / "data" / "finops.db"
SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"


def connect(read_only: bool = True) -> sqlite3.Connection:
    """Open the database. Read-only by default: you have to ask for write access explicitly."""
    if read_only:
        # mode=ro makes SQLite itself refuse any INSERT/UPDATE/DELETE on this connection.
        conn = sqlite3.connect(f"file:{DB_PATH.as_posix()}?mode=ro", uri=True)
    else:
        conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row  # rows behave like dicts: row["amount_kobo"]
    conn.execute("PRAGMA foreign_keys = ON")
    return conn