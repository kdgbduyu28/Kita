"""Peso amounts in text written by a model. Each one must come from the ledger."""

import re

from kita.money import parse_php

_NUMBER = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d{1,2})?(?!\d)"
# ₱1,234.50, PHP 1,234, P1,234 and 1,234 pesos. A bare P needs a comma: P50 may be a product code.
_PESO = re.compile(
    rf"-?(?:₱|\bPHP)\s?-?{_NUMBER}"
    r"|-?\bP\s?\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?(?!\d)"
    rf"|{_NUMBER}\s?(?:pesos?|piso)\b",
    re.IGNORECASE,
)
_FIRST_NUMBER = re.compile(_NUMBER)


def _centavos(match: str) -> int:
    m = _FIRST_NUMBER.search(match)
    if m is None:  # can't happen: every pattern above contains a number
        raise ValueError(match)
    return parse_php(m[0])


def amounts_in(text: str) -> set[int]:
    """The amounts in a text, in centavos, without their signs."""
    return {_centavos(m) for m in _PESO.findall(text)}


def unsupported(answer: str, evidence: str) -> list[str]:
    """Amounts in an answer that the evidence doesn't contain."""
    allowed = amounts_in(evidence)
    return [m for m in _PESO.findall(answer) if _centavos(m) not in allowed]
