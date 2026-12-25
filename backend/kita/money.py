"""Peso amounts as integer centavos. No floats anywhere in money paths."""

import re
from decimal import ROUND_HALF_UP, Decimal

# Optional sign or parentheses, optional currency prefix, digits with optional thousands
# commas, and 0-2 decimals. A comma decimal separator ("1.234,50") is rejected.
_PESO = re.compile(
    r"""^\s*
    (?P<open>\()?\s*
    (?P<sign>-)?\s*
    (?:₱|PHP|Php|php)?\s*
    (?P<sign2>-)?\s*
    (?P<int>\d{1,3}(?:,\d{3})+|\d+)
    (?:\.(?P<frac>\d{1,2}))?
    \s*(?P<close>\))?\s*$""",
    re.VERBOSE,
)


def parse_php(text: str) -> int:
    """Parse "₱1,234.50", "PHP 1,234", "(1,234.00)", "-12" and similar into centavos."""
    m = _PESO.match(text.replace("\u2212", "-"))  # some exports use the true minus sign
    signs = sum(bool(m[g]) for g in ("open", "sign", "sign2")) if m else 0
    if not m or bool(m["open"]) != bool(m["close"]) or signs > 1:
        raise ValueError(f"not a peso amount: {text!r}")
    whole = int(m["int"].replace(",", ""))
    frac = (m["frac"] or "").ljust(2, "0")
    centavos = whole * 100 + int(frac)
    return -centavos if signs else centavos


def format_php(centavos: int) -> str:
    """₱1,234.50, or -₱1,234.50 for negatives."""
    sign = "-" if centavos < 0 else ""
    whole, frac = divmod(abs(centavos), 100)
    return f"{sign}₱{whole:,}.{frac:02d}"


def format_php_ascii(centavos: int) -> str:
    """PHP 1,234.50, for PDFs: the standard PDF fonts have no ₱ glyph."""
    return format_php(centavos).replace("₱", "PHP ")


def pct(amount_centavos: int, rate: Decimal) -> int:
    """amount × rate, rounded half-up (away from zero) to the centavo."""
    value = (Decimal(amount_centavos) * rate).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return int(value)
