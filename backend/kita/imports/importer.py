"""Turn mapped report rows into money events. All arithmetic happens here, in code."""

from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from kita.connectors.settlements import synced_rows
from kita.imports.fingerprint import fingerprint
from kita.imports.read import Table
from kita.imports.schema import FIELD_EVENT_TYPE, REQUIRED, Mapping, TargetField
from kita.models import Channel, ColumnMappingRow, MoneyEvent, Order
from kita.money import format_php, parse_php
from kita.timeutil import MANILA

F = TargetField


@dataclass(frozen=True)
class ParsedRow:
    order_external_id: str
    settled_on: date
    amounts: dict[TargetField, int]  # signed: deductions negative
    net: int


@dataclass
class ImportResult:
    total: int = 0
    imported_events: int = 0
    already_present: int = 0
    rows_ok: int = 0
    rejected: list[dict[str, Any]] = field(default_factory=list)


class RowError(ValueError):
    pass


def parse_row(cells: list[str], headers: list[str], mapping: Mapping) -> ParsedRow:
    index = {h: i for i, h in enumerate(headers)}

    def raw(f: TargetField) -> str | None:
        c = mapping.get(f)
        if c is None or c.source is None:
            return None
        if c.source not in index:
            raise RowError(f"column {c.source!r} isn't in this file")
        return cells[index[c.source]].strip()

    order_id = raw(F.order_external_id)
    if not order_id:
        raise RowError("missing order number")
    date_text = raw(F.settled_on)
    if not date_text:
        raise RowError("missing settlement date")
    try:
        settled = datetime.strptime(date_text, mapping.date_format).date()
    except ValueError as exc:
        raise RowError(f"date {date_text!r} doesn't match {mapping.date_format}") from exc

    amounts: dict[TargetField, int] = {}
    for f, event_type in FIELD_EVENT_TYPE.items():
        if event_type is None:
            continue
        text = raw(f)
        if text is None or text == "":
            if f in REQUIRED:
                raise RowError(f"missing {f.value}")
            continue
        try:
            value = parse_php(text)
        except ValueError as exc:
            raise RowError(f"{f.value}: {exc}") from exc
        c = mapping.get(f)
        amounts[f] = -value if c and c.negate else value
    net_text = raw(F.net)
    if not net_text:
        raise RowError("missing net amount")
    try:
        net = parse_php(net_text)
    except ValueError as exc:
        raise RowError(f"net: {exc}") from exc
    total = sum(amounts.values())
    if total != net:
        raise RowError(f"components add up to {format_php(total)} but net is {format_php(net)}")
    return ParsedRow(order_id, settled, amounts, net)


def apply_import(
    db: Session, seller_id: UUID, channel: Channel, table: Table, mapping: Mapping
) -> ImportResult:
    result = ImportResult(total=len(table.rows))
    parsed: list[ParsedRow] = []
    for n, cells in enumerate(table.rows, start=table.header_row + 2):
        try:
            parsed.append(parse_row(cells, table.headers, mapping))
        except RowError as exc:
            result.rejected.append(
                {"row": n, "order": cells[0] if cells else "", "reason": str(exc)})
    result.rows_ok = len(parsed)

    if channel.kind == "tiktok" and channel.sync_cursor:
        # This shop has been connected: rows its live sync already recorded are not added again.
        seen = synced_rows(db, channel, [
            (p.order_external_id, p.settled_on, p.net, bool(p.amounts.get(F.gross)))
            for p in parsed])
        result.already_present = sum(
            1 for i in seen for amount in parsed[i].amounts.values() if amount)
        parsed = [p for i, p in enumerate(parsed) if i not in seen]

    # Orders we haven't seen get a minimal record, so every event belongs to an order.
    ext_ids = {p.order_external_id for p in parsed}
    existing = dict(
        db.execute(
            select(Order.external_id, Order.id).where(
                Order.channel_id == channel.id, Order.external_id.in_(ext_ids)
            )
        ).all()
    ) if ext_ids else {}
    for p in parsed:
        if p.order_external_id in existing:
            continue
        gross = p.amounts.get(F.gross, 0)
        order = Order(
            seller_id=seller_id, channel_id=channel.id, external_id=p.order_external_id,
            placed_at=datetime.combine(p.settled_on, time(12), tzinfo=MANILA).astimezone(UTC),
            placed_on=p.settled_on, delivered_on=None, completed_on=p.settled_on,
            status="completed", payment_method="ewallet", gross_centavos=gross,
            platform_voucher_centavos=0,
        )
        db.add(order)
        db.flush()
        existing[p.order_external_id] = order.id

    rows = []
    for p in parsed:
        for f, amount in p.amounts.items():
            event_type = FIELD_EVENT_TYPE[f]
            if amount == 0 or event_type is None:
                continue
            rows.append({
                "seller_id": seller_id, "channel_id": channel.id,
                "order_id": existing[p.order_external_id], "type": event_type.value,
                "amount_centavos": amount, "occurred_on": p.settled_on,
                "external_key": f"{p.order_external_id}:{event_type.value}",
                "meta": {"source": "import"},
            })
    inserted = 0
    for start in range(0, len(rows), 2000):  # stay well under Postgres' parameter limit
        stmt = (
            pg_insert(MoneyEvent).values(rows[start : start + 2000])
            .on_conflict_do_nothing(index_elements=["channel_id", "external_key"])
            .returning(MoneyEvent.id)
        )
        inserted += len(db.execute(stmt).all())
    result.imported_events = inserted
    result.already_present += len(rows) - inserted
    save_mapping(db, seller_id, channel.kind, table.headers, mapping)
    return result


def save_mapping(
    db: Session, seller_id: UUID, channel_kind: str, headers: list[str], mapping: Mapping
) -> None:
    """Remember a confirmed layout so the next file like it needs no review."""
    stmt = pg_insert(ColumnMappingRow).values(
        seller_id=seller_id, channel_kind=channel_kind, fingerprint=fingerprint(headers),
        mapping=mapping.model_dump(mode="json"), confirmed=True,
    )
    db.execute(
        stmt.on_conflict_do_update(
            index_elements=["seller_id", "channel_kind", "fingerprint"],
            set_={"mapping": stmt.excluded.mapping, "confirmed": True},
        )
    )
