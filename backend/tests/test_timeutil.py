from datetime import UTC, date, datetime

import pytest

from kita.timeutil import manila_date


def test_manila_date_crosses_utc_midnight() -> None:
    assert manila_date(datetime(2026, 11, 30, 15, 30, tzinfo=UTC)) == date(2026, 11, 30)
    assert manila_date(datetime(2026, 11, 30, 16, 30, tzinfo=UTC)) == date(2026, 12, 1)


def test_manila_date_rejects_naive() -> None:
    with pytest.raises(ValueError):
        manila_date(datetime(2026, 11, 30, 12, 0))
