"""Find and add the report rows an older version of the importer left out.

That version kept one amount per order and type in a channel: the first it met, under the key
"order:type". A second item, or a later refund with the same fee types, was dropped without a
word. The uploaded file is stored with its import, so it can be read again and compared with the
ledger.

Rows are matched per order, date and type. The ledger agrees with the report when it holds the
report's total for that date. When it holds a single amount from one of the report's rows, as the
old importer left it, the other rows are missing. Anything else is a conflict, and then nothing is
added for that order: an amount that may already be counted is never added again. Existing events
are only read, never changed.
"""

import hashlib
import json
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from kita.connectors.settlements import lock_channel, synced_rows
from kita.imports.importer import (
    ParsedRow,
    RowError,
    Settlement,
    ensure_orders,
    read_rows,
    recorded_money,
    rejection,
)
from kita.imports.read import Table
from kita.imports.schema import FIELD_EVENT_TYPE, Mapping, TargetField
from kita.models import Channel, MoneyEvent, Order
from kita.money import format_php
from kita.timeutil import manila_today

CHUNK = 2000  # stay well under Postgres' parameter limit
Amounts = list[tuple[int, int]]  # (row number, centavos)


class RepairRefused(ValueError):
    """This file can't be compared with the ledger safely."""


class RepairOutdated(ValueError):
    """The ledger changed after the seller saw the preview."""


@dataclass(frozen=True)
class MissingRow:
    row: int
    order: str
    settled_on: date
    amount: int  # what adding it changes: less than the row's net if part of it is recorded


@dataclass(frozen=True)
class Addition:
    order: str  # as the ledger writes it
    settled_on: date
    type: str
    amount: int
    key: str


@dataclass
class RepairPlan:
    rows_total: int = 0
    rows_present: int = 0
    missing: list[MissingRow] = field(default_factory=list)
    conflicts: list[dict[str, Any]] = field(default_factory=list)
    left_out: list[dict[str, Any]] = field(default_factory=list)  # unreadable, or an exact copy
    additions: list[Addition] = field(default_factory=list)

    @property
    def change(self) -> int:
        return sum(a.amount for a in self.additions)

    @property
    def id(self) -> str:
        """Identifies exactly these additions, so what is added is what the seller saw."""
        lines = sorted([a.key, a.settled_on.isoformat(), a.amount] for a in self.additions)
        return hashlib.sha256(json.dumps(lines).encode()).hexdigest()


@dataclass(frozen=True)
class Held:
    """One event the ledger holds for an order."""

    key: str
    type: str
    amount: int
    day: date
    source: str | None
    claimed: bool  # the live sync has tied it to a transaction


def spellings(order_id: str) -> list[str]:
    """How this order number may stand in the ledger. Older imports kept the quoting that
    spreadsheets put around long numbers, and the decimals of numeric Excel cells."""
    return [order_id, f"'{order_id}", f'="{order_id}"', f"{order_id}.00"]


def _held(db: Session, channel: Channel, order_ids: set[str]) -> dict[str, list[Held]]:
    """Events per order number, as the ledger spells it. Orders without events are included."""
    out: dict[str, list[Held]] = {}
    names = sorted({s for o in order_ids for s in spellings(o)})
    for start in range(0, len(names), CHUNK):
        for ref, e in db.execute(
            select(Order.external_id, MoneyEvent)
            .outerjoin(MoneyEvent, MoneyEvent.order_id == Order.id)
            .where(Order.channel_id == channel.id,
                   Order.external_id.in_(names[start : start + CHUNK]))
        ).all():
            events = out.setdefault(ref, [])
            if e is not None:
                events.append(Held(e.external_key, e.type, e.amount_centavos, e.occurred_on,
                                   e.meta.get("source"), "txn" in e.meta))
    return out


def _unrecorded(ref: str, day: date, type_: str, rows: Amounts, held: list[Held]) -> Amounts:
    """The rows whose amount of this type isn't in the ledger. Raises RowError if unclear."""
    total = sum(a for _, a in rows)
    # Events that no report brought in are dated by the order, so they count whatever their date.
    here = [h for h in held if h.type == type_ and (h.source != "import" or h.day == day)]
    recorded = sum(h.amount for h in here)
    if recorded == total:
        return []
    if len(here) > 1 and any(h.amount == total for h in here):
        return []  # another report covered this settlement and more
    if not here:
        return rows
    first = here[0]
    if (len(here) == 1 and first.source == "import" and not first.claimed
            and first.key == f"{ref}:{type_}"):
        kept = next((i for i, (_, a) in enumerate(rows) if a == first.amount), None)
        if kept is not None:
            return rows[:kept] + rows[kept + 1 :]
    raise RowError(f"your ledger has {format_php(recorded)} as {type_.replace('_', ' ')} on "
                   f"{day}, and this report has {format_php(total)}")


def _compare(ref: str, days: dict[date, list[tuple[int, ParsedRow]]], events: list[Held]
             ) -> tuple[list[Addition], dict[int, int]]:
    """What to add for one order, and how much of it each row brings. Raises RowError."""
    held = [h for h in events if h.source != "sync"]
    elsewhere = [h for h in held if h.source == "import" and h.day not in days]
    keys = {h.key for h in events}
    additions: list[Addition] = []
    by_row: dict[int, int] = {}
    for day, parsed in sorted(days.items()):
        by_type: defaultdict[str, Amounts] = defaultdict(list)
        for n, p in parsed:
            for f, amount in p.amounts.items():
                event_type = FIELD_EVENT_TYPE[f]
                if amount and event_type is not None:
                    by_type[event_type.value].append((n, amount))
        for type_, rows in by_type.items():
            new = _unrecorded(ref, day, type_, rows, held)
            if not new:
                continue
            total = sum(a for _, a in new)
            for h in elsewhere:
                if h.type == type_ and h.amount in {total, *(a for _, a in new)}:
                    raise RowError(
                        f"a {type_.replace('_', ' ')} of {format_php(h.amount)} is already "
                        f"recorded for this order on {h.day}, so this may be the same one")
            key = f"{ref}:{type_}"
            if key in keys:
                key = f"{key}:{day.isoformat()}"
            if key in keys:
                raise RowError(f"your ledger already has another {type_.replace('_', ' ')} "
                               f"for this order from {day}")
            keys.add(key)
            additions.append(Addition(ref, day, type_, total, key))
            for n, a in new:
                by_row[n] = by_row.get(n, 0) + a
    return additions, by_row


def plan_repair(db: Session, channel: Channel, table: Table, mapping: Mapping) -> RepairPlan:
    """Compare a report that was imported before with the ledger. Changes nothing."""
    sources = [c.source for c in mapping.columns if c.source]
    if unknown := [s for s in sources if s not in table.headers]:
        raise RepairRefused(f"these columns aren't in the file any more: {', '.join(unknown)}")
    if twice := [s for s in sources if f"{s} (2)" in table.headers]:
        # Older imports read the last of two columns with one name; newer ones read the first.
        raise RepairRefused(f"this file has more than one column called {', '.join(twice)}, so "
                            "Kita can't tell which one was imported")
    parsed, left_out = read_rows(table, mapping)
    plan = RepairPlan(rows_total=len(table.rows), left_out=left_out)

    if channel.kind == "tiktok" and channel.sync_cursor:
        seen = synced_rows(db, channel, [
            (p.order_external_id, p.settled_on, p.net, bool(p.amounts.get(TargetField.gross)))
            for _, p in parsed])
        plan.rows_present = len(seen)
        parsed = [p for i, p in enumerate(parsed) if i not in seen]

    orders: defaultdict[str, defaultdict[date, list[tuple[int, ParsedRow]]]] = defaultdict(
        lambda: defaultdict(list))
    for n, p in parsed:
        orders[p.order_external_id][p.settled_on].append((n, p))
    ledger = _held(db, channel, set(orders))
    for order_id, days in orders.items():
        names = [s for s in spellings(order_id) if s in ledger]
        ref = names[0] if names else order_id
        rows = [(n, day) for day, items in days.items() for n, _ in items]
        try:
            if len(names) > 1:
                raise RowError(f"this order is in your ledger under two numbers: "
                               f"{' and '.join(names)}")
            additions, by_row = _compare(ref, days, ledger.get(ref, []))
        except RowError as exc:
            plan.conflicts += [rejection(n, order_id, str(exc)) for n, _ in rows]
            continue
        plan.additions += additions
        plan.missing += [MissingRow(n, order_id, day, by_row[n]) for n, day in rows if n in by_row]
        plan.rows_present += sum(n not in by_row for n, _ in rows)
    plan.missing.sort(key=lambda m: m.row)
    plan.conflicts.sort(key=lambda c: c["row"])
    return plan


def apply_repair(
    db: Session, seller_id: UUID, channel: Channel, import_id: UUID, table: Table,
    mapping: Mapping, plan_id: str,
) -> RepairPlan:
    """Add the missing rows the seller agreed to. A second run finds nothing left to add."""
    lock_channel(db, channel.id)
    plan = plan_repair(db, channel, table, mapping)
    if not plan.additions:
        return plan
    if plan.id != plan_id:
        raise RepairOutdated("your ledger changed since this check; look at the new result first")

    accepted: dict[tuple[str, date], tuple[Settlement, dict[str, int]]] = {}
    for a in plan.additions:
        _, new = accepted.setdefault(
            (a.order, a.settled_on), (Settlement(a.order, a.settled_on, [], {}), {}))
        new[a.type] = a.amount
    recorded = recorded_money(db, channel, {a.order for a in plan.additions})
    orders = ensure_orders(db, seller_id, channel, list(accepted.values()), recorded)
    # The added events say which import they repaired and when.
    meta = {"source": "import",
            "repair": {"import": str(import_id), "on": manila_today().isoformat()}}
    values = [{
        "seller_id": seller_id, "channel_id": channel.id, "order_id": orders[a.order],
        "type": a.type, "amount_centavos": a.amount, "occurred_on": a.settled_on,
        "external_key": a.key, "meta": meta,
    } for a in plan.additions]
    for start in range(0, len(values), CHUNK):
        # No "on conflict": a key that exists after all must undo everything, not be skipped.
        db.execute(pg_insert(MoneyEvent).values(values[start : start + CHUNK]))
    return plan
