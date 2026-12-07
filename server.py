# FinOps MCP server. This file only *exposes* finops logic as MCP tools.
import functools
import logging
import sqlite3
import sys
import time
import uuid
from datetime import date
from typing import Annotated, Literal

from pydantic import Field

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from finops import queries, reconciliation
from finops.errors import FinOpsError, QueryTimeout, Unavailable
from finops.models import (DiscrepancyReport, ExpectedSettlement, MerchantSummary,
                           SettlementStatusReport, TransactionList)

# stdout is the MCP protocol channel: all logs MUST go to stderr.
logging.basicConfig(stream=sys.stderr, level=logging.INFO,
                    format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("finops")

mcp = MCPServer(
    "finops",
    instructions=(
        "Tools for a payment settlement and reconciliation system (Nigerian naira). "
        "Settlements are T+1: transactions on business_date D are paid out on D+1. "
        "All dates are UTC, format YYYY-MM-DD. Money fields ending in _kobo are exact "
        "integers (100 kobo = 1 naira); use them for any arithmetic. "
        "To reconcile a day, call find_discrepancies first; use the other tools to drill in. "
        "Errors start with a code in brackets, e.g. [NOT_FOUND]; 'retryable: no' means "
        "change the arguments instead of repeating the call."
    ),
)

READ_ONLY = ToolAnnotations(readOnlyHint=True, idempotentHint=True, openWorldHint=False)

# Reusable, validated parameter types
MerchantId = Annotated[str, Field(pattern=r"^M\d{3}$", description="Merchant ID, e.g. M001")]
Day = Annotated[date, Field(description="Date in YYYY-MM-DD (UTC)")]


def _classify(exc: Exception) -> FinOpsError | None:
    """Translate low-level exceptions into our error types. None = unknown (a bug)."""
    if isinstance(exc, FinOpsError):
        return exc
    if isinstance(exc, sqlite3.OperationalError):
        msg = str(exc).lower()
        if "interrupted" in msg:
            return QueryTimeout("The query exceeded its time budget. Narrow the date range "
                                "or filter by merchant_id.")
        if "locked" in msg or "unable to open" in msg:
            return Unavailable("The settlement database is busy or unreachable. Try again shortly.")
    if isinstance(exc, FileNotFoundError):
        return Unavailable("The settlement database is not available.")
    return None


def guarded(fn):
    """Wrap every tool: one call id, timing, a log line per call, and consistent errors.

    functools.wraps copies the signature and annotations, so the SDK still builds the
    same input/output schemas from the original function.
    """
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        call_id = uuid.uuid4().hex[:8]
        started = time.perf_counter()
        try:
            result = fn(*args, **kwargs)
        except Exception as exc:
            ms = (time.perf_counter() - started) * 1000
            err = _classify(exc)
            if err is None:
                # Our bug: full traceback in the log, nothing internal sent to the model.
                log.exception("call=%s tool=%s args=%s outcome=INTERNAL ms=%.0f",
                              call_id, fn.__name__, kwargs, ms)
                raise ToolError(f"[INTERNAL] Unexpected error (ref {call_id}). It has been logged. "
                                "retryable: no") from None
            log.warning("call=%s tool=%s args=%s outcome=%s ms=%.0f msg=%s",
                        call_id, fn.__name__, kwargs, err.code, ms, err)
            raise ToolError(f"[{err.code}] {err} retryable: {'yes' if err.retryable else 'no'}") from None
        log.info("call=%s tool=%s args=%s outcome=OK ms=%.0f",
                 call_id, fn.__name__, kwargs, (time.perf_counter() - started) * 1000)
        return result
    return wrapper



# Read-only data tools 
@mcp.tool(annotations=READ_ONLY)
@guarded
def get_transactions(
    start_date: Day,
    end_date: Day,
    merchant_id: MerchantId | None = None,
    status: Literal["successful", "failed", "reversed"] | None = None,
    settlement_state: Annotated[
        Literal["paid", "pending", "failed", "not_settled"] | None,
        Field(description="Filter successful transactions by the state of their settlement. "
                          "Use 'not_settled', 'pending' or 'failed' to find unsettled money."),
    ] = None,
    limit: Annotated[int, Field(ge=1, le=200)] = 50,
) -> TransactionList:
    """Retrieve payment transactions created between start_date and end_date (inclusive, max 31 days).

    Each successful transaction shows which settlement (if any) includes it and that
    settlement's state. Totals cover all matching rows even when the list is truncated.
    """
    return queries.get_transactions(start_date, end_date, merchant_id, status, settlement_state, limit)


@mcp.tool(annotations=READ_ONLY)
@guarded
def get_settlement_status(business_date: Day, merchant_id: MerchantId | None = None) -> SettlementStatusReport:
    """Check settlement payouts for one business date (the day the transactions happened).

    Returns each merchant's settlement status (paid / pending / failed), the recorded net
    amount and the amount actually paid, plus merchants that have no settlement at all.
    This reports what was RECORDED; use find_discrepancies to check it against transactions.
    """
    return queries.get_settlement_status(business_date, merchant_id)


@mcp.tool(annotations=READ_ONLY)
@guarded
def get_merchant_summary(merchant_id: MerchantId, start_date: Day, end_date: Day) -> MerchantSummary:
    """Summarise one merchant's performance over a date range (max 31 days).

    Includes fee terms, transaction counts by status, success rate, successful volume
    by channel, and how many settlements were paid, pending or failed.
    """
    return queries.get_merchant_summary(merchant_id, start_date, end_date)



# Reconciliation tools
@mcp.tool(annotations=READ_ONLY)
@guarded
def calculate_expected_settlement(merchant_id: MerchantId, business_date: Day) -> ExpectedSettlement:
    """Recompute what one merchant SHOULD be paid for one business date, from its transactions.

    expected net = successful transactions - fees (merchant's percentage, capped per transaction).
    Compares that with the recorded settlement and the amount actually paid, and returns
    how much is still owed to the merchant (negative = overpaid).
    """
    return reconciliation.calculate_expected_settlement(merchant_id, business_date)


@mcp.tool(annotations=READ_ONLY)
@guarded
def find_discrepancies(business_date: Day, merchant_id: MerchantId | None = None) -> DiscrepancyReport:
    """Reconcile one business date: compare transactions, settlement records and actual payouts.

    Detects: successful transactions missing from settlements, transactions settled twice,
    failed/reversed transactions that were settled, item amount mismatches, payouts that
    differ from the recorded net, pending/failed settlements, and missing settlements.
    Returns each discrepancy with severity and explanation, plus each affected merchant's
    position (expected vs paid). Start here for any reconciliation question.
    """
    return reconciliation.find_discrepancies(business_date, merchant_id)


if __name__ == "__main__":
    mcp.run()