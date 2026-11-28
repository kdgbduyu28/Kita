from functools import lru_cache

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel

from kita.auth.deps import CurrentUser

router = APIRouter(prefix="/demo", tags=["demo"])


class SampleFile(BaseModel):
    name: str
    channel_kind: str
    description: str


DESCRIPTIONS = {
    "shopee-income-nov-2026.csv": ("shopee", "Shopee income report, November (known layout)"),
    "lazada-statement-nov-2026.xlsx": ("lazada", "Lazada account statement, November (Excel)"),
    "tiktok-settlement-nov-2026.csv": ("tiktok", "TikTok Shop settlement, November"),
    "shopee-income-new-layout.csv": ("shopee", "Shopee report in a layout Kita hasn't seen"),
}


@lru_cache(maxsize=1)
def _files() -> dict[str, bytes]:
    from kita.demo.generate import generate
    from kita.demo.reports import sample_reports

    return sample_reports(generate(7))


@lru_cache(maxsize=1)
def _certificates() -> dict[str, bytes]:
    """A fresh 2307 for Lakbay Bags' Lazada Q3 2026, the quarter the demo is missing."""
    from dataclasses import replace

    from kita.demo.certificates import PAYORS, CertificateFacts, render_certificate
    from kita.demo.generate import generate
    from kita.domain.withholding import quarter_of

    truth = generate(7)
    lazada = next(c.id for c in truth.channels if c.kind == "lazada")
    tax = -sum(e.amount_centavos for e in truth.events if e.channel_id == lazada
               and e.type == "withholding_tax" and quarter_of(e.occurred_on) == "2026-Q3")
    facts = CertificateFacts("lazada", "2026-Q3", PAYORS["lazada"][0], PAYORS["lazada"][1],
                             "Lakbay Bags (demo seller)", "123-456-789-00000", tax * 100, tax)
    return {"2307-lazada-2026-Q3.pdf": render_certificate(replace(facts))}


@router.get("/sample-certificates")
def list_certificates(_user: CurrentUser) -> list[str]:
    return list(_certificates())


@router.get("/sample-certificates/{name}")
def get_certificate(name: str, _user: CurrentUser) -> Response:
    files = _certificates()
    if name not in files:
        raise HTTPException(404, "no such sample file")
    return Response(files[name], media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/sample-reports")
def list_samples(_user: CurrentUser) -> list[SampleFile]:
    return [SampleFile(name=n, channel_kind=k, description=d) for n, (k, d) in DESCRIPTIONS.items()]


@router.get("/sample-reports/{name}")
def get_sample(name: str, _user: CurrentUser) -> Response:
    files = _files()
    if name not in files:
        raise HTTPException(404, "no such sample file")
    media = (
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        if name.endswith(".xlsx")
        else "text/csv"
    )
    return Response(
        files[name], media_type=media,
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )
