"""Groww retail NSE option premium estimates; round each component to paise."""
from decimal import Decimal, ROUND_HALF_UP


def charges(premium, side, brokerage=2000):
    if side not in ("BUY", "SELL") or premium <= 0:
        raise ValueError("Expected a positive executed premium and BUY or SELL")

    def rate(amount, percent):
        return int((Decimal(amount) * Decimal(percent) / 100).quantize(
            Decimal("1"), rounding=ROUND_HALF_UP))

    fees = dict(brokerage=brokerage, exchange=rate(premium, "0.03503"),
                sebi=rate(premium, "0.0001"), ipft=rate(premium, "0.0005"))
    fees["gst"] = rate(sum(fees.values()), "18")
    fees["stt"] = rate(premium, "0.15") if side == "SELL" else 0
    fees["stamp"] = rate(premium, "0.003") if side == "BUY" else 0
    return fees
