"""FinOps MCP server. This file only *exposes* finops logic as MCP tools.

Run in the Inspector:  uv run mcp dev server.py
"""
import logging
import sys
from datetime import date
from typing import Annotated, Literal

from pydantic import Field

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from finops import queries
from finops.models import MerchantSummary, SettlementStatusReport, TransactionList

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
        "integers (100 kobo = 1 naira); use them for any arithmetic."
    ),
)

READ_ONLY = ToolAnnotations(readOnlyHint=True, openWorldHint=False)

# Reusable, validated parameter types. These constraints end up in the JSON schema
# the model sees, AND are enforced by the SDK before our function is ever called.
MerchantId = Annotated[str, Field(pattern=r"^M\d{3}$", description="Merchant ID, e.g. M001")]
Day = Annotated[date, Field(description="Date in YYYY-MM-DD (UTC)")]


def _run(fn, *args, **kwargs):
    """Call a query, turning failures into errors the model can understand."""
    try:
        return fn(*args, **kwargs)
    except queries.QueryError as e:
        # The caller can fix this (bad range, unknown merchant): tell them exactly what's wrong.
        raise ToolError(str(e)) from e
    except Exception:
        # Anything else is OUR bug: log the details, but don't leak internals to the model.
        log.exception("Unexpected error in %s", fn.__name__)
        raise ToolError("Internal error while querying the settlement system. It has been logged.")


@mcp.tool(annotations=READ_ONLY)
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
    log.info("get_transactions %s..%s merchant=%s status=%s settlement_state=%s",
             start_date, end_date, merchant_id, status, settlement_state)
    return _run(queries.get_transactions, start_date, end_date, merchant_id, status,
                settlement_state, limit)


@mcp.tool(annotations=READ_ONLY)
def get_settlement_status(business_date: Day, merchant_id: MerchantId | None = None) -> SettlementStatusReport:
    """Check settlement payouts for one business date (the day the transactions happened).

    Returns each merchant's settlement status (paid / pending / failed), the recorded net
    amount and the amount actually paid, plus merchants that have no settlement at all.
    This reports what was RECORDED; use find_discrepancies to check it against transactions.
    """
    log.info("get_settlement_status %s merchant=%s", business_date, merchant_id)
    return _run(queries.get_settlement_status, business_date, merchant_id)


@mcp.tool(annotations=READ_ONLY)
def get_merchant_summary(merchant_id: MerchantId, start_date: Day, end_date: Day) -> MerchantSummary:
    """Summarise one merchant's performance over a date range (max 31 days).

    Includes fee terms, transaction counts by status, success rate, successful volume
    by channel, and how many settlements were paid, pending or failed.
    """
    log.info("get_merchant_summary %s %s..%s", merchant_id, start_date, end_date)
    return _run(queries.get_merchant_summary, merchant_id, start_date, end_date)


if __name__ == "__main__":
    mcp.run()