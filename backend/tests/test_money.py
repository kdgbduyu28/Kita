from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from kita.money import format_php, parse_php, pct


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("₱1,234.50", 123450),
        ("1234.5", 123450),
        ("PHP 1,234", 123400),
        (" ₱ 12 ", 1200),
        ("-12.00", -1200),
        ("(1,234.00)", -123400),
        ("0", 0),
        ("Php 0.05", 5),
        ("-₱1,234.50", -123450),
        ("₱-1,234.50", -123450),
        ("PHP -12", -1200),
        ("−12.00", -1200),
    ],
)
def test_parse_php_ok(text: str, expected: int) -> None:
    assert parse_php(text) == expected


@pytest.mark.parametrize("text", ["", "abc", "1.234,50", "12.345", "₱", "1,23", "--5", "(5", "(-5)", "-₱-5", "(₱-5)"])
def test_parse_php_rejects(text: str) -> None:
    with pytest.raises(ValueError):
        parse_php(text)


def test_format_php() -> None:
    assert format_php(123450) == "₱1,234.50"
    assert format_php(-5) == "-₱0.05"
    assert format_php(0) == "₱0.00"


def test_pct_half_up() -> None:
    assert pct(1000, Decimal("0.0224")) == 22
    assert pct(125, Decimal("0.1")) == 13
    assert pct(-125, Decimal("0.1")) == -13


@given(st.integers(min_value=-10**12, max_value=10**12))
def test_format_parse_roundtrip(c: int) -> None:
    assert parse_php(format_php(c)) == c


def test_ascii_format_for_pdfs_round_trips() -> None:
    from kita.money import format_php_ascii

    assert format_php_ascii(-123_450) == "-PHP 1,234.50"
    assert parse_php(format_php_ascii(123_450)) == 123_450
