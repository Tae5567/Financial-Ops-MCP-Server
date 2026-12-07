# Output shapes for every tool. These become the tools' outputSchema in MCP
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



#Reconciliation
DiscrepancyType = Literal[
    "missing_from_settlement",   # successful transaction not in any settlement
    "duplicate_settlement_item", # same transaction settled more than once
    "settled_non_successful",    # failed/reversed transaction included in a settlement
    "item_amount_mismatch",      # settlement item amount differs from the transaction amount
    "payment_mismatch",          # amount actually paid differs from the recorded net
    "outstanding_settlement",    # settlement pending or failed: merchant not yet paid
    "no_settlement",             # merchant had successful transactions but no settlement record
]


class ExpectedSettlement(BaseModel):
    merchant_id: str
    merchant_name: str
    business_date: str
    fee_terms: str
    successful_transaction_count: int
    expected_gross_kobo: int
    expected_fee_kobo: int
    expected_net_kobo: int
    expected_net: str
    settlement_id: str | None
    settlement_status: Literal["pending", "paid", "failed"] | None
    recorded_net_kobo: int | None
    amount_paid_kobo: int | None
    variance_vs_recorded_kobo: int | None = Field(
        description="recorded_net - expected_net. Positive = settlement overstated, negative = understated")
    still_owed_to_merchant_kobo: int = Field(
        description="expected_net - amount_paid. Positive = merchant is owed money, "
                    "negative = merchant was overpaid")
    still_owed_to_merchant: str


class Discrepancy(BaseModel):
    type: DiscrepancyType
    severity: Literal["low", "medium", "high"]
    merchant_id: str
    settlement_id: str | None
    transaction_id: str | None
    amount_kobo: int = Field(description="Money affected by this discrepancy")
    amount: str
    explanation: str


class MerchantPosition(BaseModel):
    merchant_id: str
    merchant_name: str
    expected_net_kobo: int
    amount_paid_kobo: int
    still_owed_kobo: int = Field(description="Positive = owed to merchant, negative = overpaid")
    still_owed: str
    discrepancy_count: int


class DiscrepancyReport(BaseModel):
    business_date: str
    discrepancy_count: int
    by_type: dict[str, int]
    truncated: bool
    discrepancies: list[Discrepancy]
    merchant_positions: list[MerchantPosition] = Field(
        description="Per-merchant expected vs paid. Only merchants with a non-zero position "
                    "or at least one discrepancy are listed.")
    total_owed_to_merchants_kobo: int
    total_owed_to_merchants: str
    total_overpaid_kobo: int
    total_overpaid: str