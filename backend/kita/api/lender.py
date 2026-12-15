"""Forecast and capacity for the seller; share links and the public lender report."""

import hashlib
import io
import re
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from kita.auth import limits
from kita.auth.deps import CurrentUser, SellerDB
from kita.auth.limits import client_ip
from kita.db import seller_session, system_session
from kita.domain.actions import create_share_link
from kita.domain.capacity import borrowing_capacity
from kita.domain.forecast import baseline_forecast, weekly_series
from kita.domain.reconciliation import ledger_as_of
from kita.models import Channel, ExceptionRow, Forecast, Order, Seller, ShareLink, ShareView
from kita.timeutil import manila_today

router = APIRouter(tags=["lender"])


class ForecastWeek(BaseModel):
    week_start: date
    p10: int
    p50: int
    p90: int


class ChannelForecastOut(BaseModel):
    channel_id: UUID | None
    channel_name: str
    model: str
    mape: float | None
    weeks: list[ForecastWeek]


class ForecastOut(BaseModel):
    total: list[ForecastWeek]
    channels: list[ChannelForecastOut]
    precomputed: bool


class CapacityOut(BaseModel):
    months: list[tuple[str, int]]
    verified_monthly_cash: int
    stability: float
    reliability: float
    capacity: int
    lines: list[dict[str, str]]
    enough_history: bool
    disclaimer: str = "Illustrative only, not a credit decision or an offer of credit."


class ShareIn(BaseModel):
    label: str = Field(min_length=1, max_length=120)
    months: int = Field(default=6, ge=3, le=12)
    days: Literal[7, 30, 90] = 30
    include_forecast: bool = True


class ShareOut(BaseModel):
    id: UUID
    label: str
    months: int
    include_forecast: bool
    expires_at: datetime
    revoked: bool
    views: int
    last_viewed_at: datetime | None
    url: str | None = None  # only right after creation


def _forecast(db: Session) -> ForecastOut:
    rows = db.execute(
        select(Forecast, Channel.display_name)
        .outerjoin(Channel, Channel.id == Forecast.channel_id)
        .order_by(Forecast.week_start)
    ).all()
    by: dict[UUID | None, ChannelForecastOut] = {}
    for f, name in rows:
        c = by.setdefault(f.channel_id, ChannelForecastOut(
            channel_id=f.channel_id, channel_name=name or "All", model=f.model, mape=f.mape,
            weeks=[]))
        c.weeks.append(ForecastWeek(week_start=f.week_start, p10=f.p10, p50=f.p50, p90=f.p90))
    precomputed = bool(by)
    if not by:
        weeks, series = weekly_series(db)
        names = dict(db.execute(select(Channel.id, Channel.display_name)).all())
        for cid, y in series.items():
            lo, mid, hi = baseline_forecast(y, 13)
            by[cid] = ChannelForecastOut(
                channel_id=cid, channel_name=names.get(cid, "?"), model="seasonal-naive",
                mape=None, weeks=[ForecastWeek(week_start=weeks[-1] + timedelta(weeks=i + 1),
                                               p10=round(lo[i]), p50=round(mid[i]),
                                               p90=round(hi[i])) for i in range(13)])
    channels = list(by.values())
    total: dict[date, list[int]] = {}
    for c in channels:
        for w in c.weeks:
            t = total.setdefault(w.week_start, [0, 0, 0])
            t[0] += w.p10
            t[1] += w.p50
            t[2] += w.p90
    return ForecastOut(
        total=[ForecastWeek(week_start=k, p10=v[0], p50=v[1], p90=v[2])
               for k, v in sorted(total.items())],
        channels=channels, precomputed=precomputed,
    )


def _capacity(db: Session) -> CapacityOut:
    c = borrowing_capacity(db, ledger_as_of(db) or manila_today())
    return CapacityOut(
        months=c.months, verified_monthly_cash=c.verified_monthly_cash, stability=c.stability,
        reliability=c.reliability, capacity=c.capacity,
        lines=[{"label": x.label, "value": x.value, "explanation": x.explanation} for x in c.lines],
        enough_history=c.enough_history,
    )


@router.get("/forecast")
def forecast(db: SellerDB) -> ForecastOut:
    return _forecast(db)


@router.get("/capacity")
def capacity(db: SellerDB) -> CapacityOut:
    return _capacity(db)


def _share_out(db: Session, link: ShareLink, url: str | None = None) -> ShareOut:
    n, last = db.execute(select(func.count(), func.max(ShareView.viewed_at))
                         .where(ShareView.link_id == link.id)).one()
    return ShareOut(id=link.id, label=link.label, months=link.months,
                    include_forecast=link.include_forecast, expires_at=link.expires_at,
                    revoked=link.revoked, views=n, last_viewed_at=last, url=url)


@router.get("/share-links")
def list_links(db: SellerDB) -> list[ShareOut]:
    links = db.scalars(select(ShareLink).order_by(ShareLink.created_at.desc())).all()
    return [_share_out(db, x) for x in links]


def share_url(request: Request, raw: str) -> str:
    origin = request.headers.get("x-forwarded-host") or request.url.netloc
    scheme = request.headers.get("x-forwarded-proto") or request.url.scheme
    return f"{scheme}://{origin}/r/{raw}"


@router.post("/share-links")
def create_link(db: SellerDB, user: CurrentUser, body: ShareIn, request: Request) -> ShareOut:
    link, raw = create_share_link(db, user.seller_id, body.label, body.months, body.days,
                                  body.include_forecast)
    return _share_out(db, link, url=share_url(request, raw))


@router.post("/share-links/{link_id}/revoke")
def revoke_link(db: SellerDB, link_id: UUID) -> ShareOut:
    link = db.get(ShareLink, link_id)
    if link is None:
        raise HTTPException(404, "share link not found")
    link.revoked = True
    db.flush()
    return _share_out(db, link)


# ---- public lender side -------------------------------------------------------------------

class LenderReport(BaseModel):
    seller_name: str
    generated_at: datetime
    expires_at: datetime
    as_of: date
    data_sources: list[dict[str, Any]]
    verified_months: list[tuple[str, int]]
    payout_reliability: float
    returns_rate: float
    open_payout_problems: int
    capacity: CapacityOut
    forecast_13_weeks: dict[str, int] | None
    notes: list[str]


# The report is reached by a bearer token in the path: keep the URL out of Referer headers and
# caches, and throttle guessing (per IP) and scraping of one link (per link).
REPORT_HEADERS = {"Referrer-Policy": "no-referrer", "Cache-Control": "no-store",
                  "X-Robots-Tag": "noindex"}
LENDER_BAD_TOKENS_PER_IP = 10
LENDER_VIEWS_PER_LINK = 60
_TOKEN_SHAPE = re.compile(r"[A-Za-z0-9_-]{20,128}")


def _resolve(token: str, request: Request) -> ShareLink:
    ip = client_ip(request)
    with system_session() as db:
        if limits.count(db, "lender_ip", ip) >= LENDER_BAD_TOKENS_PER_IP:
            raise limits.too_many("too many invalid report links; try again later", REPORT_HEADERS)
        link = None
        if _TOKEN_SHAPE.fullmatch(token):
            # Looked up by the SHA-256 of the token (unique index); the raw token is never stored.
            link = db.scalar(select(ShareLink).where(
                ShareLink.token_hash == hashlib.sha256(token.encode()).digest()))
        if link is None or link.revoked or link.expires_at <= datetime.now(UTC):
            limits.hit(db, "lender_ip", ip)
            link = None
        elif limits.count(db, "lender_link", str(link.id)) >= LENDER_VIEWS_PER_LINK:
            raise limits.too_many("this report was opened too often; try again later",
                                  REPORT_HEADERS)
        else:
            limits.hit(db, "lender_link", str(link.id))
    if link is None:
        # Same answer for unknown, revoked and expired links.
        raise HTTPException(404, "this report link isn't valid", headers=REPORT_HEADERS)
    return link


def _log_view(link: ShareLink, request: Request, fmt: str) -> None:
    ip = client_ip(request)
    with system_session() as db:
        db.add(ShareView(seller_id=link.seller_id, link_id=link.id, format=fmt,
                         ip_hash=hashlib.sha256(f"kita:{ip}".encode()).hexdigest() if ip else None,
                         user_agent=(request.headers.get("user-agent") or "")[:200]))


def build_report(link: ShareLink) -> LenderReport:
    with seller_session(link.seller_id) as db:
        seller = db.get(Seller, link.seller_id)
        as_of = ledger_as_of(db) or manila_today()
        cap = _capacity(db)
        sources = [
            {"channel": name, "kind": kind, "last_activity": str(last) if last else None}
            for name, kind, last in db.execute(
                select(Channel.display_name, Channel.kind, func.max(Order.placed_on))
                .outerjoin(Order, Order.channel_id == Channel.id)
                .group_by(Channel.id, Channel.display_name, Channel.kind)
            ).all()
        ]
        counts = dict(db.execute(
            select(Order.status, func.count()).where(Order.status.in_(("completed", "returned")))
            .group_by(Order.status)).all())
        returns_rate = counts.get("returned", 0) / max(1, sum(counts.values()))
        problems = db.scalar(select(func.count()).select_from(ExceptionRow).where(
            ExceptionRow.status == "open",
            ExceptionRow.kind.in_(("payout_mismatch", "missing_deposit"))))
        fc = _forecast(db) if link.include_forecast else None
    months = cap.months[-link.months:]
    return LenderReport(
        seller_name=seller.name if seller else "Seller", generated_at=datetime.now(UTC),
        expires_at=link.expires_at, as_of=as_of, data_sources=sources, verified_months=months,
        payout_reliability=cap.reliability, returns_rate=round(returns_rate, 4),
        open_payout_problems=problems or 0, capacity=cap,
        forecast_13_weeks={k: sum(getattr(w, k) for w in fc.total) for k in ("p10", "p50", "p90")}
        if fc else None,
        notes=["Cash figures are bank and GCash deposits matched to platform payouts.",
               "Contains no information about individual shoppers.", cap.disclaimer],
    )


@router.get("/lender/reports/{token}")
def lender_report(token: str, request: Request, response: Response) -> LenderReport:
    link = _resolve(token, request)
    _log_view(link, request, "json")
    response.headers.update(REPORT_HEADERS)
    return build_report(link)


@router.get("/lender/reports/{token}/pdf")
def lender_report_pdf(token: str, request: Request) -> Response:
    link = _resolve(token, request)
    _log_view(link, request, "pdf")
    pdf = render_report_pdf(build_report(link))
    disposition = 'attachment; filename="kita-lender-report.pdf"'
    return Response(pdf, media_type="application/pdf",
                    headers={"Content-Disposition": disposition, **REPORT_HEADERS})


def render_report_pdf(r: LenderReport) -> bytes:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    from kita.money import format_php_ascii as format_php

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    _, h = A4
    y = h - 60

    def line(text: str, size: int = 10, bold: bool = False, gap: int = 16) -> None:
        nonlocal y
        c.setFont("Helvetica-Bold" if bold else "Helvetica", size)
        c.drawString(50, y, text)
        y -= gap

    line(f"Kita lender report: {r.seller_name}", 15, True, 22)
    line(f"Data as of {r.as_of}; generated {r.generated_at:%Y-%m-%d}; "
         f"link expires {r.expires_at:%Y-%m-%d}", 9)
    y -= 8
    line("Verified monthly cash (deposits matched to payouts)", 11, True)
    for month, amount in r.verified_months:
        line(f"  {month}: {format_php(amount)}")
    y -= 6
    line("Borrowing capacity (illustrative)", 11, True)
    for item in r.capacity.lines:
        line(f"  {item['label']}: {item['value']}  ({item['explanation']})", 9)
    y -= 6
    line(f"Payout reliability {r.payout_reliability:.0%}; returns rate {r.returns_rate:.1%}; "
         f"open payout problems {r.open_payout_problems}")
    if r.forecast_13_weeks:
        f = r.forecast_13_weeks
        line(f"Next 13 weeks of payouts: {format_php(f['p50'])} expected "
             f"({format_php(f['p10'])} to {format_php(f['p90'])})")
    y -= 6
    line("Data sources", 11, True)
    for s in r.data_sources:
        line(f"  {s['channel']} ({s['kind']}), last activity {s['last_activity']}", 9)
    y -= 10
    for note in r.notes:
        line(note, 8, gap=12)
    c.showPage()
    c.save()
    return buf.getvalue()

