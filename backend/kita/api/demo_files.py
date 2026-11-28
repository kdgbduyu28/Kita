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
