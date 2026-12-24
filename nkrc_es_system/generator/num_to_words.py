"""
Converts amounts to words for the ES document's approval-sentence, e.g.:
  USD 13,629.00  -> "USD Thirteen Thousand Six Hundred Twenty-Nine Only"
  INR 1,178,227.05 -> "INR Eleven Lakh Seventy-Eight Thousand Two Hundred Twenty-Seven Only"

USD (and other international currencies) use standard thousand/million grouping.
INR uses the Indian numbering system (Lakh / Crore), matching the legal-sheet convention.
"""
from num2words import num2words

_ONES = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine",
         "Ten", "Eleven", "Twelve", "Thirteen", "Fourteen", "Fifteen", "Sixteen",
         "Seventeen", "Eighteen", "Nineteen"]
_TENS = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"]


def _two_digits(n):
    if n < 20:
        return _ONES[n]
    return (_TENS[n // 10] + ("-" + _ONES[n % 10] if n % 10 else "")).strip("-")


def _three_digits(n):
    if n == 0:
        return ""
    hundred, rest = divmod(n, 100)
    parts = []
    if hundred:
        parts.append(_ONES[hundred] + " Hundred")
    if rest:
        parts.append(_two_digits(rest))
    return " ".join(parts)


def indian_number_to_words(n):
    """Indian numbering: crore (10,000,000) / lakh (100,000) / thousand / hundred."""
    n = int(round(n))
    if n == 0:
        return "Zero"
    crore, n = divmod(n, 10_000_000)
    lakh, n = divmod(n, 100_000)
    thousand, n = divmod(n, 1000)
    hundred_rest = n

    parts = []
    if crore:
        parts.append(_three_digits(crore) + " Crore" if crore >= 100 else _two_digits(crore) + " Crore")
    if lakh:
        parts.append((_three_digits(lakh) if lakh >= 100 else _two_digits(lakh)) + " Lakh")
    if thousand:
        parts.append((_three_digits(thousand) if thousand >= 100 else _two_digits(thousand)) + " Thousand")
    if hundred_rest:
        parts.append(_three_digits(hundred_rest))

    return " ".join(p for p in parts if p)


def amount_in_words(amount, currency, include_fraction=False):
    """
    amount: numeric (float/int/str with commas)
    currency: 'INR' or any other code (USD/EUR/GBP...) -> uses international grouping
    Returns e.g. "USD Thirteen Thousand Six Hundred Twenty-Nine Only"

    Matches the legal-sheet convention seen on real NKRC ES drafts: paise/cents
    are dropped from the words (only whole rupees/dollars are spelled out),
    unless include_fraction=True.
    """
    if isinstance(amount, str):
        amount = float(amount.replace(",", ""))

    whole_units = int(round(amount))
    fraction = round((amount - int(amount)) * 100) if include_fraction else 0

    if currency == "INR":
        words = indian_number_to_words(whole_units)
    else:
        words = num2words(whole_units, lang="en").replace(",", "").replace(" and ", " ").title()

    result = f"{currency} {words} Only"
    if include_fraction and fraction:
        sub_unit = "Paise" if currency == "INR" else "Cents"
        if currency == "INR":
            fraction_words = indian_number_to_words(fraction)
        else:
            fraction_words = num2words(fraction, lang="en").replace(" and ", " ").title()
        result = f"{currency} {words} and {fraction_words} {sub_unit} Only"

    return result
