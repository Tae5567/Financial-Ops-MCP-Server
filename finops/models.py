"""Output shapes for every tool. These become the tools' outputSchema in MCP.

Money is given twice: exact integer kobo (for calculation) and a formatted naira
string (for display), so the model never has to do currency arithmetic itself.
"""
from typing import Literal

from pydantic import BaseModel, Field

SettlementState = Literal["paid", "pending", "failed", "not_settled"]


def naira(kobo: int | None) -> str | None:
    return None if kobo is None else f"NGN {kobo / 100:,.2f}"


class Transaction(BaseModel):
    id: str
    merchant_id: str
    reference: str
    amount_kobo: int
    amount: str = Field(description="Formatted amount, for display")
    channel: str
    status: Literal["successful", "failed", "reversed"]
    created_at: str
    settlement_state: SettlementState | None = Field(
        description="For successful transactions: state of the settlement that includes it. "
                    "'not_settled' means no settlement includes it. Null for failed/reversed."
    )
    settlement_id: str | None


class TransactionList(BaseModel):
    returned: int
    total_matching: int
    truncated: bool = Field(description="True if more rows matched than were returned; "
                                        "narrow the filters or raise limit")
    total_amount_kobo: int = Field(description="Sum over ALL matching rows, not just returned ones")
    total_amount: str
    transactions: list[Transaction]


class Settlement(BaseModel):
    id: str
    merchant_id: str
    merchant_name: str
    business_date: str
    status: Literal["pending", "paid", "failed"]
    outstanding: bool = Field(description="True if the merchant has not been paid (pending or failed)")
    transaction_count: int
    gross_kobo: int
    fee_kobo: int
    net_kobo: int
    net: str
    amount_paid_kobo: int | None
    amount_paid: str | None
    paid_at: str | None


class SettlementStatusReport(BaseModel):
    business_date: str
    settlements: list[Settlement]
    outstanding_count: int
    outstanding_net_kobo: int
    outstanding_net: str
    merchants_without_settlement: list[str] = Field(
        description="Active merchants with successful transactions that day but no settlement record")


class MerchantSummary(BaseModel):
    merchant_id: str
    name: str
    fee_terms: str
    settlement_account: str = Field(description="Masked account number")
    period_start: str
    period_end: str
    transaction_count: int
    successful_count: int
    failed_count: int
    reversed_count: int
    success_rate_pct: float
    successful_volume_kobo: int
    successful_volume: str
    volume_by_channel: dict[str, str]
    settlements_paid: int
    settlements_pending: int
    settlements_failed: int