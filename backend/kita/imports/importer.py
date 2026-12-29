"""Turn mapped report rows into money events. All arithmetic happens here, in code.

A report can hold several rows for one order: one per item, or a sale and a later refund. Rows of
one order settled on one date are added together, and each date is recorded once, so uploading
overlapping reports adds nothing twice. Whatever can't be told apart from money already in the
ledger is rejected with a reason, never dropped silently.
"""

import re
from collections import defaultdict
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, time
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from kita.connectors.settlements import lock_channel, synced_rows
from kita.imports.fingerprint import fingerprint
from kita.imports.read import Table
from kita.imports.schema import FIELD_EVENT_TYPE, REQUIRED, Mapping, TargetField
from kita.models import Channel, ColumnMappingRow, MoneyEvent, Order
from kita.money import format_php, parse_php
from kita.timeutil import MANILA, manila_date

F = TargetField
MAX_ORDER_ID = 120
CHUNK = 2000  # stay well under Postgres' parameter limit
# How Excel shows a long number it has rounded: 5.78123E+17.
_SHORTENED = re.compile(r"\d(\.\d+)?[eE]\+\d+")
_ISO = re.compile(r"\d{4}-\d{2}-\d{2}")
_DASHES = {"-", "\u2013", "\u2014"}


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


@dataclass
class Settlement:
    """Everything one report says about one order on one date."""

    order_external_id: str
    settled_on: date
    rows: list[int]
    amounts: dict[str, int]  # by event type, signed


def parse_order_id(text: str) -> str:
    # Spreadsheets protect long numbers as '123 or ="123".
    order_id = re.sub(r'^="(.*)"$', r"\1", text).lstrip("'").strip()
    if not order_id:
        raise RowError("missing order number")
    if _SHORTENED.fullmatch(order_id):
        raise RowError(f"Excel shortened this order number to {order_id}. Download the report "
                       "again and upload it without opening it in Excel")
    if len(order_id) > MAX_ORDER_ID:
        raise RowError("the order number is too long; check which column it comes from")
    return order_id


def spellings(order_id: str) -> list[str]:
    """How this order number may stand in the ledger. Older imports kept the quoting that
    spreadsheets put around long numbers, and the decimals of numeric Excel cells."""
    return [order_id, f"'{order_id}", f'="{order_id}"', f"{order_id}.00"]


def known_spellings(db: Session, channel: Channel, order_ids: set[str]) -> dict[str, list[str]]:
    """The spellings under which each order already stands in the ledger, for those that do."""
    names = sorted({s for o in order_ids for s in spellings(o)})
    found: set[str] = set()
    for start in range(0, len(names), CHUNK):
        found.update(db.scalars(select(Order.external_id).where(
            Order.channel_id == channel.id,
            Order.external_id.in_(names[start : start + CHUNK]))))
    return {o: known for o in order_ids if (known := [s for s in spellings(o) if s in found])}


def parse_day(text: str, date_format: str) -> date:
    try:
        day = datetime.strptime(text, date_format).date()
    except ValueError as exc:
        # Real Excel date cells arrive as ISO, whatever the layout's text format is.
        try:
            if not _ISO.match(text):
                raise ValueError(text)
            ts = datetime.fromisoformat(text)
        except ValueError:
            raise RowError(f"date {text!r} doesn't match {date_format}") from exc
        day = manila_date(ts) if ts.tzinfo else ts.date()
    if not 2000 <= day.year <= 2100:
        raise RowError(f"date {text!r} reads as the year {day.year}")
    return day


def parse_row(cells: list[str], headers: list[str], mapping: Mapping) -> ParsedRow:
    index = {h: i for i, h in enumerate(headers)}

    def raw(f: TargetField) -> str | None:
        c = mapping.get(f)
        if c is None or c.source is None:
            return None
        if c.source not in index:
            raise RowError(f"column {c.source!r} isn't in this file")
        return cells[index[c.source]].strip()

    order_id = parse_order_id(raw(F.order_external_id) or "")
    date_text = raw(F.settled_on)
    if not date_text:
        raise RowError("missing settlement date")
    settled = parse_day(date_text, mapping.date_format)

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
            value = 0 if text in _DASHES else parse_php(text)
        except ValueError as exc:
            raise RowError(f"{f.value}: {exc}") from exc
        c = mapping.get(f)
        amounts[f] = -value if c and c.negate else value
    net_text = raw(F.net)
    if not net_text:
        raise RowError("missing net amount")
    try:
        net = 0 if net_text in _DASHES else parse_php(net_text)
    except ValueError as exc:
        raise RowError(f"net: {exc}") from exc
    total = sum(amounts.values())
    if total != net:
        raise RowError(f"components add up to {format_php(total)} but net is {format_php(net)}")
    return ParsedRow(order_id, settled, amounts, net)


def group_rows(rows: list[tuple[int, ParsedRow]]) -> list[Settlement]:
    groups: dict[tuple[str, date], Settlement] = {}
    for n, p in rows:
        g = groups.setdefault((p.order_external_id, p.settled_on),
                              Settlement(p.order_external_id, p.settled_on, [], {}))
        g.rows.append(n)
        for f, amount in p.amounts.items():
            event_type = FIELD_EVENT_TYPE[f]
            if event_type is not None:
                g.amounts[event_type.value] = g.amounts.get(event_type.value, 0) + amount
    for g in groups.values():
        g.amounts = {t: a for t, a in g.amounts.items() if a}
    return list(groups.values())


@dataclass
class Recorded:
    """What the ledger already holds for one order, apart from its live sync."""

    imported: dict[date, dict[str, int]] = field(default_factory=dict)
    other: dict[str, int] = field(default_factory=dict)
    keys: set[str] = field(default_factory=set)
    synced: bool = False

    def new_amounts(self, g: Settlement) -> dict[str, int]:
        """The amounts of a settlement still to record. Raises RowError if they conflict."""
        # Events that no report brought in are dated by the order, not by the payout, so they are
        # compared whatever their date.
        held = dict(self.other)
        for t, a in self.imported.get(g.settled_on, {}).items():
            held[t] = held.get(t, 0) + a
        for t, a in g.amounts.items():
            if t in held and held[t] != a:
                raise RowError(f"already recorded with a different {t.replace('_', ' ')}: "
                               f"{format_php(held[t])} in your ledger, {format_php(a)} here")
        if not held and "sale" in g.amounts:
            for day, amounts in self.imported.items():
                if amounts == g.amounts:
                    raise RowError(f"the same amounts are already recorded for this order on {day}")
        return {t: a for t, a in g.amounts.items() if t not in held}


def recorded_money(db: Session, channel: Channel, ext_ids: set[str]) -> defaultdict[str, Recorded]:
    out: defaultdict[str, Recorded] = defaultdict(Recorded)
    if not ext_ids:
        return out
    for e, ref in db.execute(
        select(MoneyEvent, Order.external_id).join(Order, Order.id == MoneyEvent.order_id)
        .where(MoneyEvent.channel_id == channel.id, Order.external_id.in_(ext_ids))
    ).all():
        r = out[ref]
        r.keys.add(e.external_key)
        source = e.meta.get("source")
        if source == "sync":
            r.synced = True
            continue
        held = r.imported.setdefault(e.occurred_on, {}) if source == "import" else r.other
        held[e.type] = held.get(e.type, 0) + e.amount_centavos
    return out


def read_rows(table: Table, mapping: Mapping
              ) -> tuple[list[tuple[int, ParsedRow]], list[dict[str, Any]]]:
    """A report's usable rows with their line numbers, and the rest with the reason for each."""
    id_column = mapping.get(F.order_external_id)
    id_index = (table.headers.index(id_column.source)
                if id_column and id_column.source in table.headers else 0)
    parsed: list[tuple[int, ParsedRow]] = []
    rejected: list[dict[str, Any]] = []
    first_seen: dict[tuple[str, ...], int] = {}
    for i, cells in enumerate(table.rows):
        n = table.line_numbers[i] if table.line_numbers else table.header_row + 2 + i
        label = cells[id_index] if cells else ""
        try:
            row = parse_row(cells, table.headers, mapping)
        except RowError as exc:
            rejected.append(rejection(n, label, str(exc)))
            continue
        copy_of = first_seen.setdefault(tuple(cells), n)
        if copy_of != n:
            rejected.append(rejection(
                n, label, f"an exact copy of row {copy_of}, so it was counted once"))
            continue
        parsed.append((n, row))
    return parsed, rejected


def two_numbers(names: list[str]) -> str:
    return f"this order is in your ledger under two numbers: {' and '.join(names)}"


def rejection(n: int, order: str, reason: str) -> dict[str, Any]:
    return {"row": n, "order": order[:MAX_ORDER_ID], "reason": reason}


def apply_import(
    db: Session, seller_id: UUID, channel: Channel, table: Table, mapping: Mapping
) -> ImportResult:
    lock_channel(db, channel.id)
    parsed, rejected = read_rows(table, mapping)
    result = ImportResult(total=len(table.rows), rows_ok=len(parsed), rejected=rejected)

    if channel.kind == "tiktok" and channel.sync_cursor:
        # This shop has been connected: rows its live sync already recorded are not added again.
        seen = synced_rows(db, channel, [
            (p.order_external_id, p.settled_on, p.net, bool(p.amounts.get(F.gross)))
            for _, p in parsed])
        result.already_present = sum(
            1 for i in seen for amount in parsed[i][1].amounts.values() if amount)
        parsed = [p for i, p in enumerate(parsed) if i not in seen]

    # Use the ledger's own spelling of an order number, so that its money is found and not added
    # a second time under another one.
    known = known_spellings(db, channel, {p.order_external_id for _, p in parsed})
    usable: list[tuple[int, ParsedRow]] = []
    for n, p in parsed:
        names = known.get(p.order_external_id, [p.order_external_id])
        if len(names) > 1:
            result.rejected.append(rejection(n, p.order_external_id, two_numbers(names)))
            result.rows_ok -= 1
            continue
        usable.append((n, replace(p, order_external_id=names[0])))
    parsed = usable

    recorded = recorded_money(db, channel, {p.order_external_id for _, p in parsed})
    accepted: list[tuple[Settlement, dict[str, int]]] = []
    for g in group_rows(parsed):
        try:
            new = recorded[g.order_external_id].new_amounts(g)
        except RowError as exc:
            for n in g.rows:
                result.rejected.append(rejection(n, g.order_external_id, str(exc)))
            result.rows_ok -= len(g.rows)
            continue
        result.already_present += len(g.amounts) - len(new)
        accepted.append((g, new))
    result.rejected.sort(key=lambda r: r["row"])

    orders = ensure_orders(db, seller_id, channel, accepted, recorded)
    rows = []
    for g, new in accepted:
        for event_type, amount in new.items():
            key = f"{g.order_external_id}:{event_type}"
            keys = recorded[g.order_external_id].keys
            if key in keys:
                key = f"{key}:{g.settled_on.isoformat()}"
            keys.add(key)
            rows.append({
                "seller_id": seller_id, "channel_id": channel.id,
                "order_id": orders[g.order_external_id], "type": event_type,
                "amount_centavos": amount, "occurred_on": g.settled_on,
                "external_key": key, "meta": {"source": "import"},
            })
    for start in range(0, len(rows), CHUNK):
        stmt = (
            pg_insert(MoneyEvent).values(rows[start : start + CHUNK])
            .on_conflict_do_nothing(index_elements=["channel_id", "external_key"])
            .returning(MoneyEvent.id)
        )
        result.imported_events += len(db.execute(stmt).all())
    result.already_present += len(rows) - result.imported_events
    if result.rows_ok:  # a mapping that read nothing isn't worth remembering
        save_mapping(db, seller_id, channel.kind, table.headers, mapping)
    return result


def ensure_orders(
    db: Session, seller_id: UUID, channel: Channel,
    accepted: list[tuple[Settlement, dict[str, int]]], recorded: defaultdict[str, Recorded],
) -> dict[str, UUID]:
    """Orders we haven't seen get a minimal record, so every event belongs to an order."""
    first_day: dict[str, date] = {}
    new_sales: defaultdict[str, int] = defaultdict(int)
    for g, new in accepted:
        ref = g.order_external_id
        first_day[ref] = min(first_day.get(ref, g.settled_on), g.settled_on)
        new_sales[ref] += new.get("sale", 0)
    if not first_day:
        return {}
    found = {o.external_id: o for o in db.scalars(select(Order).where(
        Order.channel_id == channel.id, Order.external_id.in_(first_day)))}
    ids: dict[str, UUID] = {}
    for ref, day in first_day.items():
        order = found.get(ref)
        if order is None:
            order = Order(
                seller_id=seller_id, channel_id=channel.id, external_id=ref,
                placed_at=datetime.combine(day, time(12), tzinfo=MANILA).astimezone(UTC),
                placed_on=day, delivered_on=None, completed_on=day,
                status="completed", payment_method="ewallet", gross_centavos=new_sales[ref],
                platform_voucher_centavos=0,
            )
            db.add(order)
            db.flush()
        elif new_sales[ref]:
            # An order that only reports know about grows with the sales they add.
            r = recorded[ref]
            if r.imported and not r.other and not r.synced:
                order.gross_centavos += new_sales[ref]
        ids[ref] = order.id
    db.flush()
    return ids


def save_mapping(
    db: Session, seller_id: UUID, channel_kind: str, headers: list[str], mapping: Mapping
) -> None:
    """Remember a confirmed layout so the next file like it needs no review."""
    mapping = mapping.model_copy(update={"columns": [
        c.model_copy(update={"confidence": 1.0}) if c.source else c for c in mapping.columns]})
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
