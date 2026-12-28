"""Reports imported before every row was counted, checked again and completed."""

from collections.abc import Callable
from datetime import UTC, date, datetime
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from kita.db import seller_session
from kita.imports.importer import apply_import, parse_row
from kita.imports.read import Table, read_table
from kita.imports.repair import RepairOutdated, RepairPlan, RepairRefused, apply_repair, plan_repair
from kita.imports.schema import FIELD_EVENT_TYPE, ColumnMapping, Mapping, TargetField
from kita.models import Channel, Import, MoneyEvent, Order
from tests.factories import add_user

F = TargetField
HEADERS = ["Order ID", "Item", "Payout Date", "Product Price", "Commission", "Net Amount"]
SOURCES = {F.order_external_id: "Order ID", F.settled_on: "Payout Date", F.gross: "Product Price",
           F.commission: "Commission", F.net: "Net Amount"}
MAPPING = Mapping(columns=[ColumnMapping(field=f, source=SOURCES.get(f), confidence=1.0) for f in F])

BAG = ["A1", "Bag", "2026-11-02", "1000.00", "-80.00", "920.00"]
BELT = ["A1", "Belt", "2026-11-02", "500.00", "-40.00", "460.00"]
RETURNED = ["A1", "Belt", "2026-11-09", "-500.00", "40.00", "-460.00"]


def _table(*rows: list[str]) -> Table:
    return Table(HEADERS, list(rows), 0)


def _shop(db: Session, sid: UUID) -> Channel:
    ch = Channel(seller_id=sid, kind="shopee", display_name="Shopee")
    db.add(ch)
    db.flush()
    return ch


def _old_import(db: Session, ch: Channel, *rows: list[str], spelled: str = "{}") -> None:
    """What the importer did before: the first amount per order and type, and no more."""
    orders: dict[str, UUID] = {}
    keys: set[str] = set()
    for cells in rows:
        p = parse_row(cells, HEADERS, MAPPING)
        ref = spelled.format(p.order_external_id)
        if ref not in orders:
            order = Order(
                seller_id=ch.seller_id, channel_id=ch.id, external_id=ref,
                placed_at=datetime(2026, 11, 2, 4, tzinfo=UTC), placed_on=p.settled_on,
                delivered_on=None, completed_on=p.settled_on, status="completed",
                payment_method="ewallet", gross_centavos=p.amounts[F.gross],
                platform_voucher_centavos=0)
            db.add(order)
            db.flush()
            orders[ref] = order.id
        for f, amount in p.amounts.items():
            event_type = FIELD_EVENT_TYPE[f]
            key = f"{ref}:{event_type}"
            if amount == 0 or event_type is None or key in keys:
                continue
            keys.add(key)
            db.add(MoneyEvent(
                seller_id=ch.seller_id, channel_id=ch.id, order_id=orders[ref], type=event_type.value,
                amount_centavos=amount, occurred_on=p.settled_on, external_key=key, meta={"source": "import"}))
    db.flush()


def _repair(db: Session, ch: Channel, *rows: list[str]) -> RepairPlan:
    seen = plan_repair(db, ch, _table(*rows), MAPPING)
    return apply_repair(db, ch.seller_id, ch, uuid4(), _table(*rows), MAPPING, seen.id)


def _total(db: Session) -> int:
    return int(db.scalar(select(func.coalesce(func.sum(MoneyEvent.amount_centavos), 0))) or 0)


def _count(db: Session) -> int:
    return int(db.scalar(select(func.count()).select_from(MoneyEvent)) or 0)


def test_missing_rows_are_found_then_added_once(make_seller: Callable[[str], UUID]) -> None:
    sid = make_seller("A")
    rows = [BAG, BELT, RETURNED]
    with seller_session(sid) as db:
        ch = _shop(db, sid)
        _old_import(db, ch, *rows)
        before = {e.id: (e.amount_centavos, e.occurred_on, e.external_key) for e in db.scalars(select(MoneyEvent))}
        assert _total(db) == 92_000

        plan = plan_repair(db, ch, _table(*rows), MAPPING)
        assert [(m.row, m.amount) for m in plan.missing] == [(3, 46_000), (4, -46_000)]
        assert (plan.rows_present, plan.change, plan.conflicts) == (1, 0, [])
        assert _count(db) == 2  # looking changes nothing

        _repair(db, ch, *rows)
        db.expire_all()
        assert (_total(db), _count(db)) == (92_000, 6)
        assert db.scalars(select(Order)).one().gross_centavos == 100_000
        for id_, was in before.items():
            e = db.get(MoneyEvent, id_)
            assert e is not None and (e.amount_centavos, e.occurred_on, e.external_key) == was

        again = _repair(db, ch, *rows)
        assert (again.missing, again.additions, again.rows_present, _count(db)) == ([], [], 3, 6)
        # The ordinary import agrees with a repaired ledger.
        normal = apply_import(db, sid, ch, _table(*rows), MAPPING)
        assert (normal.imported_events, normal.rejected) == (0, [])


def test_the_total_changes_by_the_missing_rows(make_seller: Callable[[str], UUID]) -> None:
    sid = make_seller("A")
    with seller_session(sid) as db:
        ch = _shop(db, sid)
        _old_import(db, ch, BAG, BELT)
        assert _repair(db, ch, BAG, BELT).change == 46_000
        db.expire_all()
        assert _total(db) == 138_000 and db.scalars(select(Order)).one().gross_centavos == 150_000
        added = db.scalars(select(MoneyEvent).where(MoneyEvent.external_key == "A1:sale:2026-11-02")).one()
        assert added.meta["source"] == "import" and added.meta["repair"]["import"]


def test_identical_items_are_counted_each(make_seller: Callable[[str], UUID]) -> None:
    # Three bags at one price: the amounts are the same, the rows are not.
    bags = [[*BAG[:1], colour, *BAG[2:]] for colour in ("Red", "Blue", "Green")]
    later = ["A1", "Black", "2026-11-05", *BAG[3:]]
    sid = make_seller("A")
    with seller_session(sid) as db:
        ch = _shop(db, sid)
        _old_import(db, ch, *bags, later)
        plan = _repair(db, ch, *bags, later)
        assert [m.row for m in plan.missing] == [3, 4, 5] and plan.rows_present == 1
        assert _total(db) == 4 * 92_000
        assert _repair(db, ch, *bags, later).additions == []


def test_an_exact_copy_stays_out_as_in_a_new_import(make_seller: Callable[[str], UUID]) -> None:
    sid = make_seller("A")
    with seller_session(sid) as db:
        ch = _shop(db, sid)
        _old_import(db, ch, BAG, BAG)
        plan = _repair(db, ch, BAG, BAG)
        assert plan.additions == [] and "exact copy of row 2" in plan.left_out[0]["reason"]
        assert _total(db) == 92_000


@pytest.mark.parametrize("spelled", ["'{}", '="{}"', "{}.00"])
def test_order_numbers_older_imports_spelled_differently(make_seller: Callable[[str], UUID], spelled: str) -> None:
    sid = make_seller("A")
    with seller_session(sid) as db:
        ch = _shop(db, sid)
        _old_import(db, ch, BAG, BELT, spelled=spelled)
        plan = _repair(db, ch, BAG, BELT)
        assert [m.row for m in plan.missing] == [3] and _total(db) == 138_000
        assert db.scalar(select(func.count()).select_from(Order)) == 1
        assert _repair(db, ch, BAG, BELT).additions == []


def test_an_order_recorded_under_two_numbers_is_left_alone(make_seller: Callable[[str], UUID]) -> None:
    sid = make_seller("A")
    with seller_session(sid) as db:
        ch = _shop(db, sid)
        _old_import(db, ch, BAG, BELT, spelled="'{}")
        _old_import(db, ch, BAG)
        plan = _repair(db, ch, BAG, BELT)
        assert plan.additions == [] and "two numbers" in plan.conflicts[0]["reason"]


def test_a_changed_amount_is_a_conflict_for_the_whole_order(make_seller: Callable[[str], UUID]) -> None:
    sid = make_seller("A")
    other = ["B2", *BAG[1:]]
    other_item = ["B2", *BELT[1:]]
    rows = [BAG, BELT, RETURNED, other, other_item]
    with seller_session(sid) as db:
        ch = _shop(db, sid)
        _old_import(db, ch, *rows)
        sale = db.scalars(select(MoneyEvent).where(MoneyEvent.external_key == "A1:sale")).one()
        sale.amount_centavos = 99_000
        db.flush()
        plan = _repair(db, ch, *rows)
        assert [c["row"] for c in plan.conflicts] == [2, 3, 4]
        assert "₱990.00" in plan.conflicts[0]["reason"] and "₱1,500.00" in plan.conflicts[0]["reason"]
        assert [m.order for m in plan.missing] == ["B2"]  # other orders are still repaired
        db.expire_all()
        assert sale.amount_centavos == 99_000
        assert _total(db) == 99_000 - 8_000 + 138_000


def test_a_moved_event_is_not_added_again(make_seller: Callable[[str], UUID]) -> None:
    sid = make_seller("A")
    with seller_session(sid) as db:
        ch = _shop(db, sid)
        _old_import(db, ch, BAG)
        for e in db.scalars(select(MoneyEvent)):
            e.occurred_on = date(2026, 11, 4)
        db.flush()
        plan = _repair(db, ch, BAG)
        assert plan.additions == [] and "2026-11-04" in plan.conflicts[0]["reason"]


def test_a_later_report_adds_the_refund_the_older_import_lost(make_seller: Callable[[str], UUID]) -> None:
    # Two files, both imported before: the second one's fees had the same keys as the first's.
    sid = make_seller("A")
    with seller_session(sid) as db:
        ch = _shop(db, sid)
        _old_import(db, ch, BAG)
        plan = _repair(db, ch, RETURNED)
        assert (len(plan.missing), plan.change, _total(db)) == (1, -46_000, 46_000)
        assert _repair(db, ch, BAG).additions == []


def test_a_smaller_report_agrees_with_a_ledger_that_has_more(make_seller: Callable[[str], UUID]) -> None:
    sid = make_seller("A")
    with seller_session(sid) as db:
        ch = _shop(db, sid)
        _old_import(db, ch, BAG, BELT)
        _repair(db, ch, BAG, BELT)
        plan = _repair(db, ch, BAG)
        assert (plan.additions, plan.conflicts, plan.rows_present) == ([], [], 1)


def test_money_no_report_brought_in_is_a_conflict(make_seller: Callable[[str], UUID]) -> None:
    sid = make_seller("A")
    with seller_session(sid) as db:
        ch = _shop(db, sid)
        _old_import(db, ch, BAG)
        for e in db.scalars(select(MoneyEvent)):
            e.meta = {}
        db.flush()
        plan = _repair(db, ch, BAG, BELT)
        assert plan.additions == [] and len(plan.conflicts) == 2


def test_rows_the_live_sync_already_brought_in_are_not_added(make_seller: Callable[[str], UUID]) -> None:
    sid = make_seller("A")
    with seller_session(sid) as db:
        ch = _shop(db, sid)
        ch.kind, ch.sync_cursor = "tiktok", {"shop_id": "1"}
        _old_import(db, ch, BAG, BELT)
        order = db.scalars(select(Order)).one()
        db.add(MoneyEvent(
            seller_id=sid, channel_id=ch.id, order_id=order.id, type="sale", amount_centavos=46_000,
            occurred_on=date(2026, 11, 2), external_key="tt:T2:sale",
            meta={"source": "sync", "txn": "T2", "ref": "A1"}))
        db.flush()
        plan = _repair(db, ch, BAG, BELT)
        assert (plan.additions, plan.rows_present, _total(db)) == ([], 2, 138_000)


def test_only_what_the_seller_saw_is_added(make_seller: Callable[[str], UUID]) -> None:
    sid = make_seller("A")
    with seller_session(sid) as db:
        ch = _shop(db, sid)
        _old_import(db, ch, BAG, BELT)
        with pytest.raises(RepairOutdated):
            apply_repair(db, sid, ch, uuid4(), _table(BAG, BELT), MAPPING, "something else")
        assert _count(db) == 2


def test_a_repeated_column_name_is_refused(make_seller: Callable[[str], UUID]) -> None:
    sid = make_seller("A")
    with seller_session(sid) as db:
        table = Table([*HEADERS, "Product Price (2)"], [[*BAG, "7.00"]], 0)
        with pytest.raises(RepairRefused, match="more than one column called Product Price"):
            plan_repair(db, _shop(db, sid), table, MAPPING)


# ---- through the API ------------------------------------------------------------------------

def _csv(*rows: list[str]) -> bytes:
    return "\n".join(",".join(r) for r in [HEADERS, *rows]).encode()


def _login(client: TestClient, email: str) -> dict[str, str]:
    client.post("/api/v1/auth/login", json={"email": email, "password": "pass-1234"})
    return {"X-CSRF-Token": client.cookies["kita_csrf"]}


def _old_upload(sid: UUID, email: str, *rows: list[str]) -> tuple[str, str]:
    """An import as the older version left it. Returns the import's and the channel's id."""
    import hashlib

    add_user(sid, email)
    content = _csv(*rows)
    with seller_session(sid) as db:
        ch = _shop(db, sid)
        _old_import(db, ch, *rows)
        imp = Import(
            seller_id=sid, channel_id=ch.id, filename="nov.csv", content=content,
            sha256=hashlib.sha256(content).hexdigest(), status="imported",
            mapping=MAPPING.model_dump(mode="json"), rows_total=len(rows), rows_imported=len(rows))
        db.add(imp)
        db.flush()
        return str(imp.id), str(ch.id)


def _upload(client: TestClient, h: dict[str, str], channel_id: str, content: bytes) -> dict:  # type: ignore[type-arg]
    r = client.post("/api/v1/imports", data={"channel_id": channel_id},
                    files={"file": ("again.csv", content, "text/csv")}, headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def test_uploading_the_same_report_again_leads_to_its_repair(
    client: TestClient, make_seller: Callable[[str], UUID]
) -> None:
    sid = make_seller("A")
    import_id, channel_id = _old_upload(sid, "a@example.com", BAG, BELT)
    h = _login(client, "a@example.com")
    again = _upload(client, h, channel_id, _csv(BAG, BELT))
    assert again["duplicate"] is True and again["id"] == import_id
    assert [i["id"] for i in client.get("/api/v1/imports/earlier").json()] == [import_id]

    url = f"/api/v1/imports/{import_id}/repair"
    check = client.get(url).json()
    assert (check["rows_present"], check["rows_missing"], check["change"], check["applied"]) == (1, 1, 46_000, False)
    assert check["missing"] == [{"row": 3, "order": "A1", "settled_on": "2026-11-02", "amount": 46_000}]
    assert client.post(url, json={"plan_id": check["plan_id"]}).status_code == 403  # no CSRF token
    assert client.post(url, json={"plan_id": "old"}, headers=h).status_code == 409

    done = client.post(url, json={"plan_id": check["plan_id"]}, headers=h).json()
    assert done["applied"] is True and done["rows_missing"] == 1
    twice = client.post(url, json={"plan_id": check["plan_id"]}, headers=h).json()
    assert (twice["applied"], twice["rows_missing"], twice["rows_present"]) == (False, 0, 2)
    with seller_session(sid) as db:
        assert _total(db) == 138_000


def test_a_different_file_that_looks_alike_is_not_a_repair(
    client: TestClient, make_seller: Callable[[str], UUID]
) -> None:
    sid = make_seller("A")
    import_id, channel_id = _old_upload(sid, "a@example.com", BAG, BELT)
    h = _login(client, "a@example.com")
    # Same layout, same item, another order.
    alike = _upload(client, h, channel_id, _csv(["A2", *BAG[1:]]))
    assert alike["duplicate"] is False and alike["id"] != import_id
    assert client.get(f"/api/v1/imports/{alike['id']}/repair").status_code == 409
    with seller_session(sid) as db:
        assert _total(db) == 92_000


def test_another_seller_cannot_see_or_repair_an_import(
    client: TestClient, make_seller: Callable[[str], UUID]
) -> None:
    sid = make_seller("A")
    import_id, _ = _old_upload(sid, "a@example.com", BAG, BELT)
    with seller_session(sid) as db:
        ch = db.scalars(select(Channel)).one()
        plan_id = plan_repair(db, ch, read_table(_csv(BAG, BELT), "x.csv"), MAPPING).id
    add_user(make_seller("B"), "b@example.com")
    h = _login(client, "b@example.com")
    url = f"/api/v1/imports/{import_id}/repair"
    assert client.get("/api/v1/imports/earlier").json() == []
    assert client.get(url).status_code == 404
    assert client.post(url, json={"plan_id": plan_id}, headers=h).status_code == 404
    with seller_session(sid) as db:
        assert _total(db) == 92_000
