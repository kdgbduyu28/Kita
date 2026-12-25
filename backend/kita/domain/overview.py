"""The monthly money waterfall: gross sales down to net, plus cash received and still owed."""

import calendar
from datetime import date
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from kita.api.schemas import ChannelAmount, OverviewOut
from kita.models import Channel, ExceptionRow, MoneyEvent, Payout
from kita.models.enums import EventType

BUCKETS: dict[str, tuple[EventType, ...]] = {
    "gross_sales": (EventType.sale,),
    "seller_vouchers": (EventType.seller_voucher,),
    "commission": (EventType.commission,),
    "fees": (EventType.transaction_fee, EventType.service_fee),
    "shipping": (
        EventType.shipping_fee_charged,
        EventType.shipping_subsidy,
        EventType.return_shipping,
    ),
    "refunds": (EventType.refund,),
    "withholding": (EventType.withholding_tax,),
    "other": (EventType.adjustment,),
}


LUMP_PAYOUTS = ("paymongo",)


def month_end(month: date) -> date:
    return month.replace(day=calendar.monthrange(month.year, month.month)[1])


def owed_by_channel(db: Session, until: date | None = None) -> dict[UUID, int]:
    """Earned but not yet paid out, per channel. Every screen that shows it uses this."""
    events = (select(MoneyEvent.channel_id, func.sum(MoneyEvent.amount_centavos))
              .where(MoneyEvent.payout_id.is_(None)).group_by(MoneyEvent.channel_id))
    # These channels pay lump sums that don't say which payments they cover, so what they paid
    # comes off the total instead.
    lumps = (select(Payout.channel_id, func.sum(Payout.amount_centavos))
             .join(Channel, Channel.id == Payout.channel_id)
             .where(Channel.kind.in_(LUMP_PAYOUTS),
                    ~select(MoneyEvent.id).where(MoneyEvent.payout_id == Payout.id).exists())
             .group_by(Payout.channel_id))
    if until:
        events = events.where(MoneyEvent.occurred_on <= until)
        lumps = lumps.where(Payout.paid_on <= until)
    owed = {cid: int(v) for cid, v in db.execute(events).all()}
    for cid, paid in db.execute(lumps).all():
        # Payouts can cover payments from before the channel was connected.
        owed[cid] = max(0, owed.get(cid, 0) - int(paid))
    return {cid: v for cid, v in owed.items() if v}


def month_overview(db: Session, month: date) -> OverviewOut:
    first, last = month.replace(day=1), month_end(month)

    by_type = dict(
        db.execute(
            select(MoneyEvent.type, func.sum(MoneyEvent.amount_centavos))
            .where(MoneyEvent.occurred_on.between(first, last))
            .group_by(MoneyEvent.type)
        ).all()
    )
    buckets = {
        name: int(sum(by_type.get(t.value, 0) or 0 for t in types))
        for name, types in BUCKETS.items()
    }
    received = db.scalar(
        select(func.coalesce(func.sum(Payout.amount_centavos), 0)).where(
            Payout.paid_on.between(first, last)
        )
    )
    owed = owed_by_channel(db, last)
    channels = {c.id: c for c in db.scalars(select(Channel).where(Channel.id.in_(owed)))}
    latest = db.scalar(select(func.max(MoneyEvent.occurred_on)))
    open_exceptions = db.scalar(
        select(func.count()).select_from(ExceptionRow).where(ExceptionRow.status == "open")
    )

    return OverviewOut(
        month=f"{first:%Y-%m}",
        **buckets,
        net=sum(buckets.values()),
        received=int(received or 0),
        owed_by_channel=[
            ChannelAmount(channel_id=cid, kind=channels[cid].kind,
                          display_name=channels[cid].display_name, amount=amount)
            for cid, amount in sorted(owed.items(), key=lambda t: -t[1])
        ],
        latest_month_with_data=f"{latest:%Y-%m}" if latest else None,
        open_exceptions=int(open_exceptions or 0),
    )
