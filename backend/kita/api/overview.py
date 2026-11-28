import re
from datetime import date

from fastapi import APIRouter, HTTPException, Query

from kita.api.schemas import OverviewOut
from kita.auth.deps import SellerDB
from kita.domain.overview import month_overview
from kita.timeutil import manila_today

router = APIRouter(tags=["overview"])
_MONTH = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])$")


def parse_month(value: str | None) -> date:
    if value is None:
        return manila_today().replace(day=1)
    m = _MONTH.match(value)
    if not m:
        raise HTTPException(422, "month must look like YYYY-MM")
    return date(int(m[1]), int(m[2]), 1)


@router.get("/overview")
def overview(db: SellerDB, month: str | None = Query(default=None)) -> OverviewOut:
    return month_overview(db, parse_month(month))
