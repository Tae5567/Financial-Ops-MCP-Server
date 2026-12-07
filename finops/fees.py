# The fee rule. One definition, used by the seed script AND by reconciliation


def fee_for(amount_kobo: int, fee_bps: int, cap_kobo: int) -> int:
 # Percentage fee in basis points, rounded down to the kobo, capped per transaction
    return min(amount_kobo * fee_bps // 10_000, cap_kobo)