"""The monthly money waterfall: gross sales down to net, plus cash received and still owed."""

import calendar
from datetime import date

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


def month_end(month: date) -> date:
    return month.replace(day=calendar.monthrange(month.year, month.month)[1])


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
    owed_sum = func.sum(MoneyEvent.amount_centavos)
    owed_rows = db.execute(
        select(Channel.id, Channel.kind, Channel.display_name, owed_sum)
        .join(MoneyEvent, MoneyEvent.channel_id == Channel.id)
        .where(MoneyEvent.payout_id.is_(None), MoneyEvent.occurred_on <= last)
        .group_by(Channel.id, Channel.kind, Channel.display_name)
        .having(owed_sum != 0)
        .order_by(owed_sum.desc())
    ).all()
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
            ChannelAmount(channel_id=r[0], kind=r[1], display_name=r[2], amount=int(r[3]))
            for r in owed_rows
        ],
        latest_month_with_data=f"{latest:%Y-%m}" if latest else None,
        open_exceptions=int(open_exceptions or 0),
    )
