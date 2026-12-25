import hashlib
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, File, Form, Header, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select

from kita.ai.extract_2307 import extract_certificate
from kita.ai.router import AllRoutesFailed, routes_for
from kita.auth.deps import CurrentUser, SellerDB
from kita.auth.limits import use_ai
from kita.domain.reconciliation import ledger_as_of
from kita.domain.withholding import withholding_summary
from kita.models import Channel, EvalCandidate, TaxCertificate
from kita.timeutil import manila_today

router = APIRouter(prefix="/taxes", tags=["taxes"])
MAX_BYTES = 5 * 1024 * 1024
MAX_CENTAVOS = 10**13  # ₱100 billion: anything above is a typing mistake


class TaxRowOut(BaseModel):
    channel_id: UUID
    channel_name: str
    period: str
    ledger_withheld: int
    expected_withheld: int
    certificate_id: UUID | None
    certificate_withheld: int | None
    status: str


class CertificateOut(BaseModel):
    id: UUID
    channel_id: UUID | None
    period: str | None
    payor_name: str | None
    payor_tin: str | None
    payee_tin: str | None
    atc: str | None
    income_payment: int | None
    tax_withheld: int | None
    filename: str
    method: str
    route: str | None
    status: str
    extraction: dict[str, Any]


class ConfirmIn(BaseModel):
    channel_id: UUID
    period: str = Field(pattern=r"^20\d{2}-Q[1-4]$")
    payor_name: str | None = Field(default=None, max_length=200)
    payor_tin: str | None = Field(default=None, max_length=20)
    payee_tin: str | None = Field(default=None, max_length=20)
    atc: str | None = Field(default=None, max_length=10)
    income_payment: int | None = Field(default=None, ge=0, le=MAX_CENTAVOS)
    tax_withheld: int = Field(ge=0, le=MAX_CENTAVOS)


def _out(c: TaxCertificate) -> CertificateOut:
    return CertificateOut(
        id=c.id, channel_id=c.channel_id, period=c.period, payor_name=c.payor_name,
        payor_tin=c.payor_tin, payee_tin=c.payee_tin, atc=c.atc,
        income_payment=c.income_payment_centavos, tax_withheld=c.tax_withheld_centavos,
        filename=c.filename, method=c.method, route=c.route, status=c.status,
        extraction=c.extraction,
    )


@router.get("/summary")
def summary(db: SellerDB, year: int | None = None) -> list[TaxRowOut]:
    as_of = ledger_as_of(db) or manila_today()
    return [TaxRowOut(**r.__dict__) for r in withholding_summary(db, as_of, year)]


@router.get("/certificates")
def certificates(db: SellerDB) -> list[CertificateOut]:
    rows = db.scalars(
        select(TaxCertificate).order_by(TaxCertificate.period.desc(), TaxCertificate.filename)
    ).all()
    return [_out(c) for c in rows]


@router.post("/certificates")
def upload_certificate(
    db: SellerDB,
    user: CurrentUser,
    file: Annotated[UploadFile, File()],
    channel_id: Annotated[UUID | None, Form()] = None,
    source: Annotated[Literal["upload", "sample"], Form()] = "upload",
    x_claude_key: Annotated[str | None, Header()] = None,
) -> CertificateOut:
    if user.is_demo and source != "sample":
        raise HTTPException(403, "real uploads are switched off in the demo; try a sample file")
    if channel_id is not None and db.get(Channel, channel_id) is None:
        raise HTTPException(422, "unknown channel")
    content = file.file.read(MAX_BYTES + 1)
    if len(content) > MAX_BYTES:
        raise HTTPException(413, "files must be 5 MB or smaller")
    if not content.startswith(b"%PDF"):
        raise HTTPException(422, "upload the 2307 as a PDF")
    sha = hashlib.sha256(content).hexdigest()
    existing = db.scalar(select(TaxCertificate).where(TaxCertificate.sha256 == sha))
    if existing:
        return _out(existing)
    routes = routes_for("extract_2307", source=source, claude_key=x_claude_key)
    if not routes:
        raise HTTPException(503, "no AI model is available to read the certificate right now")
    use_ai(user.id)
    try:
        fields, label = extract_certificate(content, routes)
    except AllRoutesFailed as exc:
        raise HTTPException(503, "the AI models couldn't read this certificate") from exc
    cert = TaxCertificate(
        seller_id=user.seller_id, channel_id=channel_id, period=fields.period,
        # Cut to the columns' sizes: a model can return a whole paragraph.
        payor_name=(fields.payor_name or "")[:200] or None,
        payor_tin=(fields.payor_tin or "")[:20] or None,
        payee_tin=(fields.payee_tin or "")[:20] or None,
        atc=(fields.atc or "")[:10] or None, income_payment_centavos=fields.income_payment_centavos,
        tax_withheld_centavos=fields.tax_withheld_centavos,
        filename=(file.filename or "2307.pdf")[:300], sha256=sha, content=content,
        extraction=fields.model_dump(), method="llm", route=label, status="needs_review",
    )
    db.add(cert)
    db.flush()
    return _out(cert)


@router.post("/certificates/{cert_id}/confirm")
def confirm_certificate(db: SellerDB, cert_id: UUID, body: ConfirmIn) -> CertificateOut:
    cert = db.get(TaxCertificate, cert_id)
    if cert is None:
        raise HTTPException(404, "certificate not found")
    if db.get(Channel, body.channel_id) is None:
        raise HTTPException(422, "unknown channel")
    cert.channel_id = body.channel_id
    cert.period = body.period
    cert.payor_name, cert.payor_tin = body.payor_name, body.payor_tin
    cert.payee_tin = body.payee_tin
    cert.atc = body.atc
    cert.income_payment_centavos = body.income_payment
    cert.tax_withheld_centavos = body.tax_withheld
    if cert.method == "llm" and (
        cert.extraction.get("tax_withheld_centavos") != body.tax_withheld
        or cert.extraction.get("period") != body.period
    ):
        cert.extraction = {**cert.extraction, "corrected_by_seller": True}
        db.add(EvalCandidate(seller_id=cert.seller_id, source="certificate", ref_id=cert.id,
                             payload={"extracted": cert.extraction,
                                      "confirmed": body.model_dump(mode="json")}))
    cert.status = "confirmed"
    db.flush()
    return _out(cert)
