from collections.abc import Callable
from uuid import UUID

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.exc import IntegrityError

from kita.db import seller_session
from kita.models import Channel, MoneyEvent
from kita.models.enums import ChannelKind


def _q(db_url: str, sql: str) -> object:
    eng = create_engine(db_url)
    with eng.connect() as c:
        value = c.execute(text(sql)).scalar()
    eng.dispose()
    return value


def test_tables_live_in_kita_schema(db_url: str) -> None:
    kita = _q(db_url, "select count(*) from pg_tables where schemaname='kita'")
    public = _q(
        db_url,
        "select count(*) from pg_tables where schemaname='public' "
        "and tablename in ('sellers','users','orders','money_events')",
    )
    assert isinstance(kita, int) and kita >= 12
    assert public == 0


def test_roles_and_vector_extension(db_url: str) -> None:
    assert _q(db_url, "select count(*) from pg_roles where rolname in ('kita_app','kita_readonly')") == 2
    assert _q(db_url, "select count(*) from pg_extension where extname='vector'") == 1


def test_no_public_api_exposure(db_url: str) -> None:
    assert _q(db_url, "select has_schema_privilege('anon', 'kita', 'USAGE')") is False
    assert _q(db_url, "select has_table_privilege('anon', 'kita.users', 'SELECT')") is False
    assert _q(db_url, "select has_table_privilege('authenticated', 'kita.orders', 'SELECT')") is False


def test_app_role_cannot_read_auth_tables(db_url: str) -> None:
    assert _q(db_url, "select has_table_privilege('kita_app', 'kita.users', 'SELECT')") is False
    assert _q(db_url, "select has_table_privilege('kita_app', 'kita.auth_sessions', 'SELECT')") is False


def test_duplicate_event_key_rejected(make_seller: Callable[[str], UUID]) -> None:
    sid = make_seller("A")
    from datetime import date

    with pytest.raises(IntegrityError), seller_session(sid) as s:
        ch = Channel(seller_id=sid, kind=ChannelKind.shopee, display_name="Shopee")
        s.add(ch)
        s.flush()
        for _ in range(2):
            s.add(
                MoneyEvent(
                    seller_id=sid,
                    channel_id=ch.id,
                    type="sale",
                    amount_centavos=100,
                    occurred_on=date(2026, 11, 1),
                    external_key="o1:sale",
                )
            )
        s.flush()


def test_invalid_enum_rejected(make_seller: Callable[[str], UUID]) -> None:
    sid = make_seller("A")
    with pytest.raises(IntegrityError), seller_session(sid) as s:
        s.add(Channel(seller_id=sid, kind="amazon", display_name="x"))
        s.flush()


def test_channel_visible_to_owner(make_seller: Callable[[str], UUID]) -> None:
    sid = make_seller("A")
    with seller_session(sid) as s:
        s.add(Channel(seller_id=sid, kind=ChannelKind.lazada, display_name="Lazada"))
    with seller_session(sid) as s:
        assert s.scalars(select(Channel.display_name)).all() == ["Lazada"]
