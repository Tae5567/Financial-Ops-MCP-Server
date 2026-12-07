import sqlite3
import time

from finops.db import connect


SLOW_SQL = """
    WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM n WHERE x < 50000000)
    SELECT COUNT(*) FROM n
"""

conn = connect(timeout_s=0.5)
start = time.perf_counter()
try:
    conn.execute(SLOW_SQL).fetchone()
    print("Finished (this should not happen)")
except sqlite3.OperationalError as e:
    print(f"Stopped after {time.perf_counter() - start:.2f}s -> sqlite3.OperationalError: {e}")