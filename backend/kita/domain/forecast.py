"""13-week cash-in forecast from weekly payout totals.

`statsforecast` AutoETS when available (the nightly job), else a seasonal-naive baseline. Both are
backtested by rolling origin, and the forecast keeps whichever had the lower MAPE.

    uv run --group forecast python -m kita.domain.forecast   # precompute for every seller
"""

import math
import statistics
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from kita.models import Channel, Forecast, MoneyEvent, Payout

HORIZON = 13
MIN_WEEKS = 12
Series = list[float]
ForecastFn = Callable[[Series, int], tuple[Series, Series, Series]]  # p10, p50, p90


def week_start(d: date) -> date:
    return d - timedelta(days=d.weekday())


def weekly_series(db: Session) -> tuple[list[date], dict[UUID, Series]]:
    rows = db.execute(
        select(Payout.channel_id, Payout.paid_on, Payout.amount_centavos)
    ).all()
    if not rows:
        return [], {}
    first = week_start(min(r.paid_on for r in rows))
    last = week_start(max(r.paid_on for r in rows))
    weeks = [first + timedelta(weeks=i) for i in range((last - first).days // 7 + 1)]
    index = {w: i for i, w in enumerate(weeks)}
    series: defaultdict[UUID, Series] = defaultdict(lambda: [0.0] * len(weeks))
    for cid, paid_on, amount in rows:
        series[cid][index[week_start(paid_on)]] += amount
    return weeks, dict(series)


def baseline_forecast(y: Series, h: int) -> tuple[Series, Series, Series]:
    """Mean of the last 4 weeks, with a band from the spread of recent weeks."""
    recent = y[-8:] if len(y) >= 8 else y
    level = statistics.fmean(y[-4:]) if y else 0.0
    sd = statistics.pstdev(recent) if len(recent) > 1 else level * 0.25
    p50 = [level] * h
    return ([max(0.0, level - 1.2816 * sd)] * h, p50, [level + 1.2816 * sd] * h)


def statsforecast_forecast(y: Series, h: int) -> tuple[Series, Series, Series]:
    import pandas as pd
    from statsforecast import StatsForecast
    from statsforecast.models import AutoETS

    df = pd.DataFrame({"unique_id": "s", "ds": range(len(y)), "y": y})
    sf = StatsForecast(models=[AutoETS(season_length=1)], freq=1)
    out = sf.forecast(df=df, h=h, level=[80])
    return (
        [max(0.0, v) for v in out["AutoETS-lo-80"]],
        [max(0.0, v) for v in out["AutoETS"]],
        [max(0.0, v) for v in out["AutoETS-hi-80"]],
    )


def backtest(y: Series, fn: ForecastFn, folds: int = 4, h: int = 4) -> float | None:
    """Rolling-origin MAPE over the last `folds` windows; None if there isn't enough history."""
    errors = []
    for k in range(folds, 0, -1):
        cut = len(y) - k * h
        if cut < MIN_WEEKS:
            continue
        _, p50, _ = fn(y[:cut], h)
        for actual, pred in zip(y[cut:cut + h], p50, strict=False):
            if actual > 0:
                errors.append(abs(actual - pred) / actual)
    return round(statistics.fmean(errors), 4) if errors else None


def candidates() -> dict[str, ForecastFn]:
    out: dict[str, ForecastFn] = {"seasonal-naive": baseline_forecast}
    try:
        import statsforecast  # noqa: F401

        out["autoets"] = statsforecast_forecast
    except ImportError:
        pass
    return out


@dataclass
class ChannelForecast:
    channel_id: UUID
    channel_name: str
    model: str
    mape: float | None
    weeks: list[date]
    p10: list[int]
    p50: list[int]
    p90: list[int]


def compute(db: Session) -> list[ChannelForecast]:
    weeks, series = weekly_series(db)
    if not weeks:
        return []
    names = dict(db.execute(select(Channel.id, Channel.display_name)).all())
    owed = dict(db.execute(
        select(MoneyEvent.channel_id, func.sum(MoneyEvent.amount_centavos))
        .where(MoneyEvent.payout_id.is_(None)).group_by(MoneyEvent.channel_id)
    ).all())
    future = [weeks[-1] + timedelta(weeks=i + 1) for i in range(HORIZON)]
    out = []
    for cid, y in series.items():
        scored = []
        for name, fn in candidates().items():
            try:
                mape = backtest(y, fn)
                scored.append((math.inf if mape is None else mape, name, fn, mape))
            except Exception:  # noqa: BLE001 - a model that fails just isn't chosen
                continue
        _, name, fn, mape = min(scored, key=lambda t: t[0])
        lo, mid, hi = fn(y, HORIZON)
        earned = max(0, int(owed.get(cid, 0) or 0))  # cash already earned, paid next week
        lo, mid, hi = ([lo[0] + earned] + lo[1:], [mid[0] + earned] + mid[1:],
                       [hi[0] + earned] + hi[1:])
        out.append(ChannelForecast(cid, names.get(cid, "?"), name, mape, future,
                                   [round(v) for v in lo], [round(v) for v in mid],
                                   [round(v) for v in hi]))
    return out


def store(db: Session, seller_id: UUID, forecasts: list[ChannelForecast]) -> int:
    db.execute(delete(Forecast))
    n = 0
    for f in forecasts:
        for i, w in enumerate(f.weeks):
            db.add(Forecast(seller_id=seller_id, channel_id=f.channel_id, week_start=w,
                            p10=f.p10[i], p50=f.p50[i], p90=f.p90[i], model=f.model, mape=f.mape))
            n += 1
    return n


def main() -> None:
    from kita.db import seller_session, system_session
    from kita.models import Seller

    with system_session() as db:
        sellers = db.scalars(select(Seller.id)).all()
    for sid in sellers:
        with seller_session(sid) as db:
            rows = store(db, sid, compute(db))
        print(f"{sid}: {rows} forecast rows")


if __name__ == "__main__":
    main()
