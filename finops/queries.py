"""Read-only business queries. 

Every query is parameterised (?) and every input has already been validated by the
time it gets here. Nothing in this file can write to the database: it only ever
uses connect(read_only=True).
"""
from datetime import date, datetime, timezone

from finops.db import connect
from finops.errors import InvalidArgument, NotFound
from finops.models import (MerchantSummary, Settlement, SettlementStatusReport, Transaction,
                           TransactionList, naira)

MAX_RANGE_DAYS = 31


QueryError = InvalidArgument


def check_not_future(d: date) -> None:
    today = datetime.now(timezone.utc).date()
    if d > today:
        raise QueryError(f"{d} is in the future (today is {today} UTC)")


def _check_range(start: date, end: date) -> None:
    check_not_future(start)
    if end < start:
        raise QueryError(f"end_date {end} is before start_date {start}")
    if (end - start).days + 1 > MAX_RANGE_DAYS:
        raise QueryError(f"Date range is {(end - start).days + 1} days; the maximum is {MAX_RANGE_DAYS}")


def _require_merchant(conn, merchant_id: str):
    row = conn.execute("SELECT * FROM merchants WHERE id = ?", (merchant_id,)).fetchone()
    if row is None:
        raise NotFound(f"Unknown merchant_id '{merchant_id}'")
    return row


# Each successful transaction joined to the settlement that includes it (if any).
_TXN_SELECT = """
    SELECT t.*,
           CASE WHEN t.status != 'successful' THEN NULL
                WHEN s.id IS NULL THEN 'not_settled'
                ELSE s.status END AS settlement_state,
           s.id AS settlement_id
    FROM transactions t
    LEFT JOIN settlement_items si ON si.transaction_id = t.id
    LEFT JOIN settlements s ON s.id = si.settlement_id
    WHERE substr(t.created_at, 1, 10) BETWEEN ? AND ?
"""


def get_transactions(start: date, end: date, merchant_id: str | None = None,
                     status: str | None = None, settlement_state: str | None = None,
                     limit: int = 50) -> TransactionList:
    _check_range(start, end)
    sql = _TXN_SELECT
    params: list = [start.isoformat(), end.isoformat()]
    if merchant_id:
        sql += " AND t.merchant_id = ?"
        params.append(merchant_id)
    if status:
        sql += " AND t.status = ?"
        params.append(status)
    if settlement_state:
        # Wrap so we can filter on the computed column.
        sql = f"SELECT * FROM ({sql}) WHERE settlement_state = ?"
        params.append(settlement_state)
    # GROUP BY id: a duplicated settlement item must not make a transaction appear twice here.
    sql = f"SELECT * FROM ({sql}) GROUP BY id ORDER BY created_at"

    with connect() as conn:
        if merchant_id:
            _require_merchant(conn, merchant_id)
        rows = conn.execute(sql, params).fetchall()

    total = sum(r["amount_kobo"] for r in rows)
    shown = rows[:limit]
    return TransactionList(
        returned=len(shown),
        total_matching=len(rows),
        truncated=len(rows) > limit,
        total_amount_kobo=total,
        total_amount=naira(total),
        transactions=[
            Transaction(id=r["id"], merchant_id=r["merchant_id"], reference=r["reference"],
                        amount_kobo=r["amount_kobo"], amount=naira(r["amount_kobo"]),
                        channel=r["channel"], status=r["status"], created_at=r["created_at"],
                        settlement_state=r["settlement_state"], settlement_id=r["settlement_id"])
            for r in shown
        ],
    )


def get_settlement_status(business_date: date, merchant_id: str | None = None) -> SettlementStatusReport:
    check_not_future(business_date)
    d = business_date.isoformat()
    sql = """
        SELECT s.*, m.name AS merchant_name,
               (SELECT COUNT(*) FROM settlement_items si WHERE si.settlement_id = s.id) AS item_count
        FROM settlements s JOIN merchants m ON m.id = s.merchant_id
        WHERE s.business_date = ?
    """
    params: list = [d]
    if merchant_id:
        sql += " AND s.merchant_id = ?"
        params.append(merchant_id)
    sql += " ORDER BY s.merchant_id"

    with connect() as conn:
        if merchant_id:
            _require_merchant(conn, merchant_id)
        rows = conn.execute(sql, params).fetchall()
        missing = conn.execute("""
            SELECT DISTINCT t.merchant_id FROM transactions t
            JOIN merchants m ON m.id = t.merchant_id AND m.status = 'active'
            WHERE t.status = 'successful' AND substr(t.created_at, 1, 10) = ?
              AND NOT EXISTS (SELECT 1 FROM settlements s
                              WHERE s.merchant_id = t.merchant_id AND s.business_date = ?)
              AND (? IS NULL OR t.merchant_id = ?)
        """, (d, d, merchant_id, merchant_id)).fetchall()

    settlements = [
        Settlement(id=r["id"], merchant_id=r["merchant_id"], merchant_name=r["merchant_name"],
                   business_date=r["business_date"], status=r["status"],
                   outstanding=r["status"] != "paid", transaction_count=r["item_count"],
                   gross_kobo=r["gross_kobo"], fee_kobo=r["fee_kobo"], net_kobo=r["net_kobo"],
                   net=naira(r["net_kobo"]), amount_paid_kobo=r["amount_paid_kobo"],
                   amount_paid=naira(r["amount_paid_kobo"]), paid_at=r["paid_at"])
        for r in rows
    ]
    outstanding = [s for s in settlements if s.outstanding]
    out_total = sum(s.net_kobo for s in outstanding)
    return SettlementStatusReport(
        business_date=d, settlements=settlements, outstanding_count=len(outstanding),
        outstanding_net_kobo=out_total, outstanding_net=naira(out_total),
        merchants_without_settlement=[r["merchant_id"] for r in missing],
    )


def get_merchant_summary(merchant_id: str, start: date, end: date) -> MerchantSummary:
    _check_range(start, end)
    s, e = start.isoformat(), end.isoformat()
    with connect() as conn:
        m = _require_merchant(conn, merchant_id)
        counts = {r["status"]: r for r in conn.execute("""
            SELECT status, COUNT(*) AS n, SUM(amount_kobo) AS total FROM transactions
            WHERE merchant_id = ? AND substr(created_at, 1, 10) BETWEEN ? AND ?
            GROUP BY status""", (merchant_id, s, e))}
        channels = conn.execute("""
            SELECT channel, SUM(amount_kobo) AS total FROM transactions
            WHERE merchant_id = ? AND status = 'successful'
              AND substr(created_at, 1, 10) BETWEEN ? AND ?
            GROUP BY channel ORDER BY total DESC""", (merchant_id, s, e)).fetchall()
        stl = {r["status"]: r["n"] for r in conn.execute("""
            SELECT status, COUNT(*) AS n FROM settlements
            WHERE merchant_id = ? AND business_date BETWEEN ? AND ?
            GROUP BY status""", (merchant_id, s, e))}

    def n(status: str) -> int:
        return counts[status]["n"] if status in counts else 0

    total_count = sum(r["n"] for r in counts.values())
    volume = counts["successful"]["total"] if "successful" in counts else 0
    return MerchantSummary(
        merchant_id=m["id"], name=m["name"],
        fee_terms=f"{m['fee_bps'] / 100:.2f}% per transaction, capped at {naira(m['fee_cap_kobo'])}",
        settlement_account=m["settlement_account"], period_start=s, period_end=e,
        transaction_count=total_count, successful_count=n("successful"),
        failed_count=n("failed"), reversed_count=n("reversed"),
        success_rate_pct=round(100 * n("successful") / total_count, 1) if total_count else 0.0,
        successful_volume_kobo=volume, successful_volume=naira(volume),
        volume_by_channel={r["channel"]: naira(r["total"]) for r in channels},
        settlements_paid=stl.get("paid", 0), settlements_pending=stl.get("pending", 0),
        settlements_failed=stl.get("failed", 0),
    )