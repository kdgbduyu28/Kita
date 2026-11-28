from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, text

from kita.rules_data import RULES, rule_value


def test_rule_value_lookup() -> None:
    assert rule_value("fee.commission.shopee", date(2026, 5, 1)) == Decimal("0.08")
    with pytest.raises(KeyError):
        rule_value("withholding.rr16_2023.rate", date(2023, 12, 31))


def test_rules_loaded_with_sources(db_url: str) -> None:
    eng = create_engine(db_url)
    with eng.connect() as c:
        assert c.execute(text("select count(*) from kita.rules")).scalar() == len(RULES)
        missing = c.execute(
            text("select count(*) from kita.rules where key like 'withholding.%' and source_url is null")
        ).scalar()
    eng.dispose()
    assert missing == 0
