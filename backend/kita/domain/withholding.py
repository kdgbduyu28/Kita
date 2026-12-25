"""RR 16-2023 withholding by platform and quarter: ledger vs rule vs BIR Form 2307."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from kita.models import Channel, MoneyEvent, TaxCertificate
from kita.money import format_php, pct
from kita.rules_data import RR16_START, rule_value

MARKETPLACES = ("shopee", "lazada", "tiktok")
MISMATCH_TOLERANCE = 100  # ₱1.00
CERT_GRACE_DAYS = 30


def quarter_of(d: date) -> str:
    return f"{d.year}-Q{(d.month - 1) // 3 + 1}"


def quarter_bounds(period: str) -> tuple[date, date]:
    year, q = int(period[:4]), int(period[-1])
    start = date(year, 3 * (q - 1) + 1, 1)
    end = date(year + (q == 4), (3 * q) % 12 + 1, 1) - timedelta(days=1)
    return start, end


@dataclass(frozen=True)
class TaxRow:
    channel_id: UUID
    channel_name: str
    period: str
    ledger_withheld: int  # positive centavos
    expected_withheld: int
    certificate_id: UUID | None
    certificate_withheld: int | None
    status: str  # ok | missing | mismatch | pending | no_withholding


def withholding_summary(db: Session, as_of: date, year: int | None = None) -> list[TaxRow]:
    channels = db.execute(
        select(Channel.id, Channel.display_name).where(Channel.kind.in_(MARKETPLACES))
    ).all()
    if not channels:
        return []
    ids = [c.id for c in channels]
    events = db.execute(
        select(MoneyEvent.channel_id, MoneyEvent.occurred_on, MoneyEvent.type,
               func.sum(MoneyEvent.amount_centavos))
        .where(MoneyEvent.channel_id.in_(ids),
               MoneyEvent.type.in_(("withholding_tax", "sale", "seller_voucher")))
        .group_by(MoneyEvent.channel_id, MoneyEvent.occurred_on, MoneyEvent.type)
    ).all()
    withheld: defaultdict[tuple[UUID, str], int] = defaultdict(int)
    base: defaultdict[tuple[UUID, str, date], int] = defaultdict(int)
    for cid, day, type_, amount in events:
        if day < RR16_START:
            continue
        key = (cid, quarter_of(day))
        if year and day.year != year:
            continue
        if type_ == "withholding_tax":
            withheld[key] -= int(amount)
        else:
            base[(cid, key[1], day)] += int(amount)
    expected: defaultdict[tuple[UUID, str], int] = defaultdict(int)
    for (cid, period, day), remittance in base.items():
        half = pct(remittance, rule_value("withholding.rr16_2023.base_share", day))
        expected[(cid, period)] += pct(half, rule_value("withholding.rr16_2023.rate", day))

    certs = {
        (c.channel_id, c.period): c
        # Oldest first, so a corrected certificate replaces the one it corrects.
        for c in db.scalars(select(TaxCertificate).where(TaxCertificate.status == "confirmed")
                            .order_by(TaxCertificate.created_at, TaxCertificate.id))
        if c.channel_id and c.period
    }
    names = dict(channels)
    periods = sorted({k[1] for k in list(withheld) + list(expected)})
    rows: list[TaxRow] = []
    for period in periods:
        _, end = quarter_bounds(period)
        for cid in ids:
            w, e = withheld.get((cid, period), 0), expected.get((cid, period), 0)
            cert = certs.get((cid, period))
            if w == 0 and e == 0 and cert is None:
                continue
            if cert is not None:
                gap = abs((cert.tax_withheld_centavos or 0) - w)
                status = "ok" if gap <= MISMATCH_TOLERANCE else "mismatch"
            elif w == 0:
                status = "no_withholding"
            elif as_of > end + timedelta(days=CERT_GRACE_DAYS):
                status = "missing"
            else:
                status = "pending"
            rows.append(TaxRow(cid, names[cid], period, w, e, cert.id if cert else None,
                               cert.tax_withheld_centavos if cert else None, status))
    return rows


def find_tax_issues(db: Session, as_of: date) -> list[Any]:
    from kita.domain.reconciliation import ExceptionDraft

    drafts = []
    for r in withholding_summary(db, as_of):
        if r.status == "missing":
            drafts.append(ExceptionDraft(
                kind="missing_2307", key=f"{r.channel_id}:{r.period}", severity="medium",
                title=f"No BIR Form 2307 from {r.channel_name} for {r.period}",
                amount_centavos=r.ledger_withheld, channel_id=r.channel_id,
                facts={"channel": r.channel_name, "period": r.period,
                       "withheld": format_php(r.ledger_withheld)},
            ))
        elif r.status == "mismatch":
            gap = r.ledger_withheld - (r.certificate_withheld or 0)
            drafts.append(ExceptionDraft(
                kind="2307_mismatch", key=f"{r.channel_id}:{r.period}", severity="medium",
                title=f"{r.channel_name}'s 2307 for {r.period} is off by {format_php(abs(gap))}",
                amount_centavos=gap, channel_id=r.channel_id,
                evidence={"certificate_ids": [str(r.certificate_id)]},
                facts={"channel": r.channel_name, "period": r.period,
                       "cert": format_php(r.certificate_withheld or 0),
                       "ledger": format_php(r.ledger_withheld), "gap": format_php(abs(gap))},
            ))
    return drafts

