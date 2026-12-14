from decimal import ROUND_HALF_UP, Decimal


def cents_to_display(cents: int, currency: str = "USD") -> str:
    sign = "-" if cents < 0 else ""
    amount = (Decimal(abs(cents)) / Decimal(100)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    symbol = "$" if currency == "USD" else f"{currency} "
    return f"{sign}{symbol}{amount:,.2f}"


def dollars_to_cents(amount: Decimal | str | int) -> int:
    dec = Decimal(str(amount))
    return int((dec * Decimal(100)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
