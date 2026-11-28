from collections.abc import Callable
from uuid import UUID

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError

from kita.db import SessionLocal, seller_session
from kita.models import Channel, Seller
from kita.models.enums import ChannelKind


def test_seller_cannot_see_or_write_other_sellers_rows(make_seller: Callable[[str], UUID]) -> None:
    a, b = make_seller("A"), make_seller("B")
    with seller_session(a) as s:
        ch = Channel(seller_id=a, kind=ChannelKind.shopee, display_name="Shopee")
        s.add(ch)
        s.flush()
        ch_id = ch.id
    with seller_session(b) as s:
        assert s.get(Channel, ch_id) is None
        assert s.scalar(select(func.count()).select_from(Channel)) == 0
        assert s.scalars(select(Seller.id)).all() == [b]
    with pytest.raises(DBAPIError), seller_session(b) as s:
        s.add(Channel(seller_id=a, kind=ChannelKind.lazada, display_name="x"))
        s.flush()


def test_no_seller_setting_sees_nothing(make_seller: Callable[[str], UUID]) -> None:
    a = make_seller("A")
    with seller_session(a) as s:
        s.add(Channel(seller_id=a, kind=ChannelKind.shopee, display_name="Shopee"))
    with SessionLocal() as s, s.begin():
        s.execute(text("SET LOCAL ROLE kita_app"))
        assert s.scalar(select(func.count()).select_from(Channel)) == 0
