from collections.abc import Callable
from uuid import UUID

from sqlalchemy import text

from kita.db import seller_session


def test_seller_session_sets_role_and_seller(make_seller: Callable[[str], UUID]) -> None:
    sid = make_seller("A")
    with seller_session(sid) as s:
        assert s.execute(text("select current_user")).scalar() == "kita_app"
        assert s.execute(text("select current_setting('kita.seller_id')")).scalar() == str(sid)
