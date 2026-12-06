"""Quick look at what's in the database. Run: uv run python -m scripts.peek"""
from finops.db import connect

conn = connect()  # read-only

print("Row counts:")
for table in ["merchants", "transactions", "settlements", "settlement_items", "exception_cases"]:
    n = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    print(f"  {table:<18} {n}")

print("\nYesterday's settlements:")
rows = conn.execute("""
    SELECT s.merchant_id, m.name, s.status, s.net_kobo, s.amount_paid_kobo
    FROM settlements s JOIN merchants m ON m.id = s.merchant_id
    WHERE s.business_date = date('now', '-1 day')
    ORDER BY s.merchant_id
""").fetchall()
for r in rows:
    paid = "-" if r["amount_paid_kobo"] is None else f"{r['amount_paid_kobo'] / 100:,.2f}"
    print(f"  {r['merchant_id']}  {r['name']:<22} {r['status']:<8} "
          f"net NGN {r['net_kobo'] / 100:>12,.2f}   paid NGN {paid:>12}")

# Prove the read-only connection really is read-only.
try:
    conn.execute("DELETE FROM merchants")
except Exception as e:
    print(f"\nRead-only check: DELETE was blocked -> {e}")