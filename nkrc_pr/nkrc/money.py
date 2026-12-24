"""Money helpers: Decimal parsing, Indian digit grouping and amount-in-words.

All money maths in the project goes through this module so the web app, the
database layer and the generated PR scripts always agree to the paisa.
"""
from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP, InvalidOperation

TWO = Decimal("0.01")

# minor-unit names used in "amount in words"
MINOR_NAMES = {
    "INR": "Paise",
    "USD": "Cents",
    "EUR": "Cents",
    "GBP": "Penny",
    "CHF": "Cents",
    "JPY": "Sen",
}


def D(value) -> Decimal:
    """Parse almost anything ('1,91,991.01', 12.5, None, '') into a Decimal."""
    if value is None:
        return Decimal("0")
    if isinstance(value, Decimal):
        return value
    if isinstance(value, (int,)):
        return Decimal(value)
    if isinstance(value, float):
        return Decimal(repr(value))
    s = str(value).strip().replace(",", "").replace("₹", "").replace(" ", "")
    for prefix in ("INR", "USD", "GBP", "EUR", "Rs.", "Rs"):
        if s.upper().startswith(prefix.upper()):
            s = s[len(prefix):]
    if s in ("", "-", "--", "---"):
        return Decimal("0")
    try:
        return Decimal(s)
    except InvalidOperation:
        return Decimal("0")


def q2(value) -> Decimal:
    return D(value).quantize(TWO, rounding=ROUND_HALF_UP)


def q0(value) -> Decimal:
    """Round to the nearest whole rupee (half up), kept as a 2dp Decimal."""
    return D(value).quantize(Decimal("1"), rounding=ROUND_HALF_UP).quantize(TWO)


def fmt_indian(value, places: int = 2) -> str:
    """12345678.9 -> '1,23,45,678.90' (Indian lakh/crore grouping)."""
    d = D(value)
    if places is not None:
        d = d.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
    sign = "-" if d < 0 else ""
    d = abs(d)
    s = f"{d:f}"
    whole, _, frac = s.partition(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        whole = ",".join(parts) + "," + tail
    return sign + whole + ("." + frac if frac else "")


def fmt_rate(value) -> str:
    """Exchange rate: keep up to 4 decimals but drop useless trailing zeros (min 2)."""
    d = D(value)
    s = f"{d:f}"
    if "." not in s:
        return s + ".00"
    whole, frac = s.split(".")
    frac = frac.rstrip("0")
    return f"{whole}.{frac.ljust(2, '0')}"


_ONES = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine",
         "Ten", "Eleven", "Twelve", "Thirteen", "Fourteen", "Fifteen", "Sixteen",
         "Seventeen", "Eighteen", "Nineteen"]
_TENS = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"]


def _below_100(n: int) -> str:
    if n < 20:
        return _ONES[n]
    return (_TENS[n // 10] + (" " + _ONES[n % 10] if n % 10 else "")).strip()


def _below_1000(n: int) -> str:
    h, r = divmod(n, 100)
    out = []
    if h:
        out.append(_ONES[h] + " Hundred")
    if r:
        out.append(_below_100(r))
    return " ".join(out)


def int_to_words_indian(n: int) -> str:
    """Whole number to words using Crore / Lakh / Thousand."""
    if n == 0:
        return "Zero"
    parts = []
    crore, n = divmod(n, 10_000_000)
    lakh, n = divmod(n, 100_000)
    thousand, n = divmod(n, 1000)
    if crore:
        parts.append(int_to_words_indian(crore) + " Crore")
    if lakh:
        parts.append(_below_100(lakh) + " Lakh")
    if thousand:
        parts.append(_below_100(thousand) + " Thousand")
    if n:
        parts.append(_below_1000(n))
    return " ".join(parts)


def amount_in_words(amount, currency: str = "INR", prefix: str | None = None,
                    minor_name: str | None = None) -> str:
    """'USD Two Lakh Twenty Six Thousand ... Forty Nine and Cents Thirty Nine Only'.

    prefix defaults to the currency code; pass '₹' to get the symbol form used in
    the OM.  Whole amounts end with 'Only' and carry no minor-unit clause.
    """
    d = q2(amount)
    whole = int(d)
    minor = int((d - whole) * 100)
    cur = (currency or "INR").upper()
    lead = prefix if prefix is not None else cur
    text = f"{lead} {int_to_words_indian(whole)}".strip()
    if minor:
        name = minor_name or MINOR_NAMES.get(cur, "Cents")
        mw = ("Zero " + _below_100(minor)) if minor < 10 else _below_100(minor)
        text += f" and {name} {mw}"
    return text + " Only"
