# Database connection helpers
import os
import sqlite3
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DB_PATH = PROJECT_ROOT / "data" / "finops.db"
SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"

# Time budget for any single connection's queries. Override with an environment variable.
QUERY_TIMEOUT_S = float(os.environ.get("FINOPS_QUERY_TIMEOUT_S", "5"))
LOCK_WAIT_S = 2.0  # how long to wait if another process is writing


def connect(read_only: bool = True, timeout_s: float | None = None) -> sqlite3.Connection:
    """Open the database. Read-only by default: you have to ask for write access explicitly.

    Every connection gets a deadline. SQLite calls our progress handler every 1,000
    internal steps; returning non-zero aborts the running query with
    sqlite3.OperationalError("interrupted").
    """
    if read_only:
        if not DB_PATH.exists():
            raise FileNotFoundError(f"{DB_PATH} not found. Run: uv run python -m scripts.seed")
        # as_uri() gives a proper file:///C:/... URI on Windows. mode=ro makes SQLite itself
        # refuse any INSERT/UPDATE/DELETE on this connection.
        conn = sqlite3.connect(f"{DB_PATH.as_uri()}?mode=ro", uri=True, timeout=LOCK_WAIT_S)
    else:
        conn = sqlite3.connect(DB_PATH, timeout=LOCK_WAIT_S)

    deadline = time.monotonic() + (timeout_s if timeout_s is not None else QUERY_TIMEOUT_S)
    conn.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 1_000)

    conn.row_factory = sqlite3.Row  # rows behave like dicts: row["amount_kobo"]
    conn.execute("PRAGMA foreign_keys = ON")
    return conn