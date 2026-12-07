"""Reconciliation: compare three sources of truth.

  1. transactions       - what customers actually paid
  2. settlement records - what the processor says it settled (settlements + settlement_items)
  3. amount_paid_kobo   - what actually reached the merchant's bank

Expected settlement is always recomputed from (1) using the merchant's fee terms.
We never trust a total we can recompute.
"""
from collections import Counter
from datetime import date

from finops.db import connect
from finops.fees import fee_for
from finops.models import (Discrepancy, DiscrepancyReport, ExpectedSettlement, MerchantPosition,
                           naira)
from finops.queries import QueryError, _require_merchant, check_not_future

HIGH_SEVERITY_KOBO = 5_000_000  # NGN 50,000
MAX_DISCREPANCIES = 200


def _severity(amount_kobo: int, floor: str = "low") -> str:
    level = "high" if amount_kobo >= HIGH_SEVERITY_KOBO else "medium" if amount_kobo > 0 else "low"
    order = ["low", "medium", "high"]
    return max(level, floor, key=order.index)


def _expected_for(conn, merchant, d: str) -> ExpectedSettlement:
    txns = conn.execute("""
        SELECT amount_kobo FROM transactions
        WHERE merchant_id = ? AND status = 'successful' AND substr(created_at, 1, 10) = ?
    """, (merchant["id"], d)).fetchall()
    gross = sum(t["amount_kobo"] for t in txns)
    fee = sum(fee_for(t["amount_kobo"], merchant["fee_bps"], merchant["fee_cap_kobo"]) for t in txns)
    net = gross - fee

    s = conn.execute("SELECT * FROM settlements WHERE merchant_id = ? AND business_date = ?",
                     (merchant["id"], d)).fetchone()
    paid = (s["amount_paid_kobo"] or 0) if s else 0
    owed = net - paid
    return ExpectedSettlement(
        merchant_id=merchant["id"], merchant_name=merchant["name"], business_date=d,
        fee_terms=f"{merchant['fee_bps'] / 100:.2f}%, cap {naira(merchant['fee_cap_kobo'])}",
        successful_transaction_count=len(txns),
        expected_gross_kobo=gross, expected_fee_kobo=fee, expected_net_kobo=net,
        expected_net=naira(net),
        settlement_id=s["id"] if s else None, settlement_status=s["status"] if s else None,
        recorded_net_kobo=s["net_kobo"] if s else None,
        amount_paid_kobo=s["amount_paid_kobo"] if s else None,
        variance_vs_recorded_kobo=(s["net_kobo"] - net) if s else None,
        still_owed_to_merchant_kobo=owed, still_owed_to_merchant=naira(owed),
    )


def calculate_expected_settlement(merchant_id: str, business_date: date) -> ExpectedSettlement:
    check_not_future(business_date)
    with connect() as conn:
        merchant = _require_merchant(conn, merchant_id)
        return _expected_for(conn, merchant, business_date.isoformat())


def find_discrepancies(business_date: date, merchant_id: str | None = None) -> DiscrepancyReport:
    check_not_future(business_date)
    d = business_date.isoformat()
    found: list[Discrepancy] = []

    def add(type_, merchant, amount, explanation, settlement_id=None, txn_id=None, floor="low"):
        found.append(Discrepancy(type=type_, severity=_severity(abs(amount), floor),
                                 merchant_id=merchant, settlement_id=settlement_id,
                                 transaction_id=txn_id, amount_kobo=amount, amount=naira(amount),
                                 explanation=explanation))

    with connect() as conn:
        if merchant_id:
            merchants = [_require_merchant(conn, merchant_id)]
        else:
            merchants = conn.execute("SELECT * FROM merchants WHERE status = 'active' ORDER BY id").fetchall()

        positions = []
        for m in merchants:
            mid = m["id"]
            before = len(found)
            exp = _expected_for(conn, m, d)

            # A. Successful transactions that no settlement includes.
            for t in conn.execute("""
                SELECT t.id, t.amount_kobo FROM transactions t
                WHERE t.merchant_id = ? AND t.status = 'successful' AND substr(t.created_at, 1, 10) = ?
                  AND NOT EXISTS (SELECT 1 FROM settlement_items si WHERE si.transaction_id = t.id)
            """, (mid, d)):
                add("missing_from_settlement", mid, t["amount_kobo"],
                    f"Successful transaction {t['id']} is not included in any settlement; "
                    "the merchant has not been paid for it.", exp.settlement_id, t["id"], floor="medium")

            # Items in this merchant's settlement for the day, checked against their transactions.
            items = conn.execute("""
                SELECT si.transaction_id, si.amount_kobo AS item_amount, si.settlement_id,
                       t.status, t.amount_kobo AS txn_amount
                FROM settlement_items si
                JOIN settlements s ON s.id = si.settlement_id
                JOIN transactions t ON t.id = si.transaction_id
                WHERE s.merchant_id = ? AND s.business_date = ?
            """, (mid, d)).fetchall()

            # B. Same transaction settled more than once.
            counts = Counter(i["transaction_id"] for i in items)
            for txn_id, n in counts.items():
                if n > 1:
                    item = next(i for i in items if i["transaction_id"] == txn_id)
                    extra = item["item_amount"] * (n - 1)
                    add("duplicate_settlement_item", mid, extra,
                        f"Transaction {txn_id} appears {n} times in settlement {item['settlement_id']}; "
                        "the merchant was overpaid for the extra copies.",
                        item["settlement_id"], txn_id, floor="medium")

            for i in {i["transaction_id"]: i for i in items}.values():
                # C. Failed or reversed transactions that were settled anyway.
                if i["status"] != "successful":
                    add("settled_non_successful", mid, i["item_amount"],
                        f"Transaction {i['transaction_id']} is '{i['status']}' but was included in "
                        f"settlement {i['settlement_id']}; this amount should be recovered from the merchant.",
                        i["settlement_id"], i["transaction_id"], floor="medium")
                # D. Item amount differs from the transaction amount.
                elif i["item_amount"] != i["txn_amount"]:
                    add("item_amount_mismatch", mid, i["item_amount"] - i["txn_amount"],
                        f"Settlement item for {i['transaction_id']} is {naira(i['item_amount'])} but the "
                        f"transaction is {naira(i['txn_amount'])}.", i["settlement_id"], i["transaction_id"])

            # E/F/G. The settlement itself.
            if exp.settlement_id is None:
                if exp.successful_transaction_count:
                    add("no_settlement", mid, exp.expected_net_kobo,
                        f"{exp.successful_transaction_count} successful transactions but no settlement "
                        "record exists.", floor="high")
            elif exp.settlement_status != "paid":
                add("outstanding_settlement", mid, exp.expected_net_kobo,
                    f"Settlement {exp.settlement_id} is '{exp.settlement_status}'; "
                    f"the merchant is owed {exp.expected_net}.", exp.settlement_id,
                    floor="high" if exp.settlement_status == "failed" else "medium")
            elif exp.amount_paid_kobo != exp.recorded_net_kobo:
                diff = exp.amount_paid_kobo - exp.recorded_net_kobo
                word = "less" if diff < 0 else "more"
                add("payment_mismatch", mid, diff,
                    f"Bank payout was {naira(abs(diff))} {word} than the recorded net of "
                    f"settlement {exp.settlement_id}.", exp.settlement_id, floor="medium")

            n_found = len(found) - before
            if n_found or exp.still_owed_to_merchant_kobo:
                positions.append(MerchantPosition(
                    merchant_id=mid, merchant_name=m["name"], expected_net_kobo=exp.expected_net_kobo,
                    amount_paid_kobo=exp.amount_paid_kobo or 0,
                    still_owed_kobo=exp.still_owed_to_merchant_kobo,
                    still_owed=exp.still_owed_to_merchant, discrepancy_count=n_found))

    owed = sum(p.still_owed_kobo for p in positions if p.still_owed_kobo > 0)
    over = -sum(p.still_owed_kobo for p in positions if p.still_owed_kobo < 0)
    found.sort(key=lambda x: (["high", "medium", "low"].index(x.severity), x.merchant_id))
    return DiscrepancyReport(
        business_date=d, discrepancy_count=len(found),
        by_type=dict(Counter(x.type for x in found)),
        truncated=len(found) > MAX_DISCREPANCIES, discrepancies=found[:MAX_DISCREPANCIES],
        merchant_positions=positions,
        total_owed_to_merchants_kobo=owed, total_owed_to_merchants=naira(owed),
        total_overpaid_kobo=over, total_overpaid=naira(over),
    )