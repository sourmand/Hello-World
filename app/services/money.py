"""Exact money handling: parse rupee text to integer paise, and format paise the Indian way.

Floats are never accepted or produced. All arithmetic is on int (and Decimal only
while parsing text).
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation

PAISE_PER_RUPEE = 100
LAKH_PAISE = 100_000 * PAISE_PER_RUPEE  # ₹1,00,000
CRORE_PAISE = 100 * LAKH_PAISE  # ₹1,00,00,000


def _check_int(paise: object) -> int:
    if isinstance(paise, bool) or not isinstance(paise, int):
        raise TypeError(f"amount must be int paise, got {type(paise).__name__}")
    return paise


def parse_rupees(text: str | int | Decimal) -> int:
    """Parse a rupee amount ("12,34,567.89", "₹1,000", "-500") into integer paise.

    Rejects floats and more than two decimal places.
    """
    if isinstance(text, float):
        raise TypeError("floats are not accepted for money; pass a string or Decimal")
    if isinstance(text, bool):
        raise TypeError("bool is not an amount")
    if isinstance(text, int):
        return text * PAISE_PER_RUPEE
    if isinstance(text, Decimal):
        amount = text
    elif isinstance(text, str):
        cleaned = text.strip().replace("₹", "").replace(",", "").replace(" ", "")
        if cleaned.lower().startswith("rs."):
            cleaned = cleaned[3:]
        if not cleaned:
            raise ValueError("empty amount")
        try:
            amount = Decimal(cleaned)
        except InvalidOperation as exc:
            raise ValueError(f"not an amount: {text!r}") from exc
    else:
        raise TypeError(f"cannot parse {type(text).__name__} as money")
    if not amount.is_finite():
        raise ValueError(f"not an amount: {text!r}")
    paise = amount * PAISE_PER_RUPEE
    if paise != paise.to_integral_value():
        raise ValueError(f"at most 2 decimal places allowed: {text!r}")
    return int(paise)


def _round_half_up(n: int, unit: int) -> int:
    """Round a non-negative int to the nearest multiple count of unit, halves up."""
    return (n + unit // 2) // unit


def group_indian(n: int) -> str:
    """Group a non-negative integer the Indian way: 1234567 -> '12,34,567'."""
    if n < 0:
        raise ValueError("group_indian takes a non-negative int")
    s = str(n)
    if len(s) <= 3:
        return s
    head, last3 = s[:-3], s[-3:]
    pairs = []
    while len(head) > 2:
        pairs.insert(0, head[-2:])
        head = head[:-2]
    if head:
        pairs.insert(0, head)
    return ",".join([*pairs, last3])


def format_inr(paise: int, *, show_paise: bool = False) -> str:
    """₹12,34,567 (rounded to the rupee, halves away from zero) or ₹12,34,567.89."""
    paise = _check_int(paise)
    sign = "-" if paise < 0 else ""
    a = abs(paise)
    if show_paise:
        rupees, rem = divmod(a, PAISE_PER_RUPEE)
        return f"{sign}₹{group_indian(rupees)}.{rem:02d}"
    rupees = _round_half_up(a, PAISE_PER_RUPEE)
    if rupees == 0:
        sign = ""
    return f"{sign}₹{group_indian(rupees)}"


def format_inr_short(paise: int) -> str:
    """Lakh/crore shorthand with one decimal: ₹12.3 lakh, ₹1.2 crore.

    Below ₹1 lakh the full amount is shown (₹99,999). A value that rounds up to
    100.0 lakh is shown as ₹1.0 crore.
    """
    paise = _check_int(paise)
    sign = "-" if paise < 0 else ""
    a = abs(paise)
    if _round_half_up(a, PAISE_PER_RUPEE) < 100_000:
        return format_inr(paise)
    tenths_lakh = _round_half_up(a, LAKH_PAISE // 10)
    if tenths_lakh < 1000:
        whole, tenth = divmod(tenths_lakh, 10)
        return f"{sign}₹{whole}.{tenth} lakh"
    tenths_crore = _round_half_up(a, CRORE_PAISE // 10)
    whole, tenth = divmod(tenths_crore, 10)
    return f"{sign}₹{group_indian(whole)}.{tenth} crore"


def paise_to_rupee_text(paise: int) -> str:
    """Plain editable text for a form field: 1234567 -> '12345.67'."""
    paise = _check_int(paise)
    sign = "-" if paise < 0 else ""
    rupees, rem = divmod(abs(paise), PAISE_PER_RUPEE)
    return f"{sign}{rupees}.{rem:02d}" if rem else f"{sign}{rupees}"
