import random
from datetime import date, datetime, time, timedelta, timezone

from finops.db import DB_PATH, SCHEMA_PATH, connect

random.seed(42)

MERCHANTS = [
    # id,    name,                    email,                     fee_bps, fee_cap_kobo, account
    ("M001", "Adire Threads Ltd",     "finance@adirethreads.ng", 150, 200_000, "****4821"),
    ("M002", "Kano Leatherworks",     "accounts@kanoleather.ng", 150, 200_000, "****7310"),
    ("M003", "Lekki Bites Kitchen",   "ops@lekkibites.ng",       140, 200_000, "****0952"),
    ("M004", "Ankara Prints Co",      "pay@ankaraprints.ng",     150, 200_000, "****6677"),
    ("M005", "Ibadan Pottery Studio", "hello@ibadanpottery.ng",  100, 100_000, "****2208"),
]

DAYS_OF_HISTORY = 7


def fee_for(amount_kobo: int, fee_bps: int, cap_kobo: int) -> int:
  # Percentage fee, rounded down to the kobo, capped
    return min(amount_kobo * fee_bps // 10_000, cap_kobo)


def iso(d: date, seconds_into_day: int) -> str:
    dt = datetime.combine(d, time(0, 0), tzinfo=timezone.utc) + timedelta(seconds=seconds_into_day)
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def main() -> None:
    if DB_PATH.exists():
        DB_PATH.unlink()
    DB_PATH.parent.mkdir(exist_ok=True)

    conn = connect(read_only=False)
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    conn.executemany("INSERT INTO merchants VALUES (?, ?, ?, ?, ?, ?, 'active')", MERCHANTS)
    fees = {m[0]: (m[3], m[4]) for m in MERCHANTS}

    today = datetime.now(timezone.utc).date()  # UTC everywhere, same as SQLite's date('now')
    yesterday = today - timedelta(days=1)
    txn_counter = 0
    txns_by_merchant_day: dict[tuple[str, date], list[tuple[str, int, str]]] = {}

    # 1. Transactions
    for offset in range(DAYS_OF_HISTORY, 0, -1):
        day = today - timedelta(days=offset)
        for merchant_id, *_ in MERCHANTS:
            for _ in range(random.randint(6, 12)):
                txn_counter += 1
                txn_id = f"TXN-{txn_counter:06d}"
                amount = random.choice([2_500, 5_000, 7_500, 12_000, 25_000, 48_000, 150_000]) * 100
                status = random.choices(["successful", "failed", "reversed"], weights=[88, 9, 3])[0]
                channel = random.choice(["card", "card", "bank_transfer", "ussd"])
                conn.execute(
                    "INSERT INTO transactions VALUES (?, ?, ?, ?, 'NGN', ?, ?, ?)",
                    (txn_id, merchant_id, f"REF-{txn_counter:08d}", amount, channel, status,
                     iso(day, random.randint(0, 86_399))),
                )
                txns_by_merchant_day.setdefault((merchant_id, day), []).append((txn_id, amount, status))

    # 2. Settlements (T+1): each merchant-day of successful transactions is paid out the next day.
    def settle(merchant_id: str, day: date, status: str, paid_adjust_kobo: int = 0,
               extra_items: list[tuple[str, int]] | None = None,
               skip_txn_ids: set[str] | None = None) -> None:
        bps, cap = fees[merchant_id]
        items = [(t, a) for t, a, s in txns_by_merchant_day[(merchant_id, day)]
                 if s == "successful" and t not in (skip_txn_ids or set())]
        items += extra_items or []
        gross = sum(a for _, a in items)
        fee = sum(fee_for(a, bps, cap) for _, a in items)
        net = gross - fee
        stl_id = f"STL-{merchant_id}-{day:%Y%m%d}"
        paid = net + paid_adjust_kobo if status == "paid" else None
        paid_at = iso(day + timedelta(days=1), 9 * 3600) if status == "paid" else None
        conn.execute("INSERT INTO settlements VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                     (stl_id, merchant_id, day.isoformat(), gross, fee, net, paid, status, paid_at))
        conn.executemany(
            "INSERT INTO settlement_items (settlement_id, transaction_id, amount_kobo, fee_kobo) "
            "VALUES (?, ?, ?, ?)",
            [(stl_id, t, a, fee_for(a, bps, cap)) for t, a in items],
        )

    def first_txn(merchant_id: str, day: date, status: str) -> tuple[str, int]:
        return next((t, a) for t, a, s in txns_by_merchant_day[(merchant_id, day)] if s == status)

    planted = []
    for offset in range(DAYS_OF_HISTORY, 0, -1):
        day = today - timedelta(days=offset)
        for merchant_id, *_ in MERCHANTS:
            if day != yesterday:
                settle(merchant_id, day, "paid")
                continue

            #  Yesterday: plant one problem per merchant 
            if merchant_id == "M001":
                settle(merchant_id, day, "paid", paid_adjust_kobo=-1_500_000)
                planted.append("M001: underpaid by NGN 15,000 (paid less than recorded net)")
            elif merchant_id == "M002":
                missing, _ = first_txn(merchant_id, day, "successful")
                settle(merchant_id, day, "paid", skip_txn_ids={missing})
                planted.append(f"M002: successful {missing} missing from settlement")
            elif merchant_id == "M003":
                dup = first_txn(merchant_id, day, "successful")
                settle(merchant_id, day, "paid", extra_items=[dup])
                planted.append(f"M003: {dup[0]} settled twice (duplicate item)")
            elif merchant_id == "M004":
                settle(merchant_id, day, "pending")
                planted.append("M004: settlement still pending (outstanding)")
            elif merchant_id == "M005":
                settle(merchant_id, day, "failed")
                planted.append("M005: settlement payout failed (outstanding)")

    # A customer payment reversed AFTER it was settled (chargeback/refund), two days ago, for M002.
    two_days_ago = today - timedelta(days=2)
    rev_id, _ = first_txn("M002", two_days_ago, "successful")
    conn.execute("UPDATE transactions SET status = 'reversed' WHERE id = ?", (rev_id,))
    planted.append(f"M002: {rev_id} was reversed after being settled on {two_days_ago}")

    conn.commit()
    conn.close()

    print(f"Created {DB_PATH}")
    print(f"Today is {today}; 'yesterday' is {yesterday}")
    print("Planted problems (the agent should find all of these):")
    for p in planted:
        print("  -", p)


if __name__ == "__main__":
    main()