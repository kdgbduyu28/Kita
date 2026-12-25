from datetime import UTC, date, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import select

from kita.ai.extract_2307 import Field2307, Raw2307, normalize, pdf_text
from kita.db import seller_session
from kita.demo.certificates import CertificateFacts, render_certificate
from kita.demo.reset import reset_demo
from kita.domain.withholding import quarter_bounds, quarter_of, withholding_summary
from kita.models import TaxCertificate
from kita.models.recon import ExceptionRow
from tests.factories import build_shop


def test_quarters() -> None:
    assert quarter_of(date(2026, 11, 30)) == "2026-Q4"
    assert quarter_bounds("2026-Q4") == (date(2026, 10, 1), date(2026, 12, 31))
    assert quarter_bounds("2026-Q1") == (date(2026, 1, 1), date(2026, 3, 31))


def test_demo_summary_flags_planted_tax_problems(db_url: str) -> None:
    seller_id, _ = reset_demo(7)
    with seller_session(seller_id) as db:
        rows = withholding_summary(db, date(2026, 11, 28))
        by = {(r.channel_name, r.period): r for r in rows}
        assert by[("Lazada", "2026-Q3")].status == "missing"
        assert by[("TikTok Shop", "2026-Q2")].status == "mismatch"
        assert by[("Shopee", "2026-Q2")].status == "ok"
        assert by[("Shopee", "2026-Q4")].status == "pending"
        assert all(r.status != "missing" for r in rows if r.period != "2026-Q3")
        kinds = {e.kind for e in db.scalars(select(ExceptionRow)).all()}
        assert {"missing_2307", "2307_mismatch"} <= kinds


def test_certificate_pdf_has_text_layer() -> None:
    pdf = render_certificate(CertificateFacts("shopee", "2026-Q1", "Payor (demo)", "000-111-222-00000",
                                              "Payee", "123-456-789-00000", 1_000_000, 10_000))
    text = pdf_text(pdf)
    assert "SAMPLE CERTIFICATE" in text and "PHP 100.00" in text


def _f(v: str | None, c: float = 0.95) -> Field2307:
    return Field2307(value=v, confidence=c)


def test_normalize_checks_tin_and_one_percent() -> None:
    raw = Raw2307(period_from=_f("01/01/2026"), period_to=_f("03/31/2026"), payor_name=_f("X"),
                  payor_tin=_f("12345"), payee_tin=_f("123-456-789-00000"), atc=_f("WI760"),
                  income_payment=_f("₱10,000.00"), tax_withheld=_f("₱500.00"))
    out = normalize(raw)
    assert out.period == "2026-Q1" and out.tax_withheld_centavos == 50_000
    assert "payor_tin" in out.needs_review and "tax_withheld" in out.needs_review


def test_demo_user_upload_rules(client: TestClient, db_url: str) -> None:
    reset_demo(7)
    client.post("/api/v1/auth/demo")
    h = {"X-CSRF-Token": client.cookies["kita_csrf"]}
    r = client.post("/api/v1/taxes/certificates", files={"file": ("x.pdf", b"%PDF-1.4", "application/pdf")}, headers=h)
    assert r.status_code == 403
    summary = client.get("/api/v1/taxes/summary").json()
    assert any(row["status"] == "missing" for row in summary)


def test_the_newest_certificate_counts_and_bad_values_are_refused(client: TestClient, db_url: str) -> None:
    sid, _ = reset_demo(7)
    client.post("/api/v1/auth/demo")
    h = {"X-CSRF-Token": client.cookies["kita_csrf"]}
    with seller_session(sid) as db:
        row = next(r for r in withholding_summary(db, date(2026, 11, 28)) if r.status == "mismatch")
        fixed = TaxCertificate(seller_id=sid, filename="fixed.pdf", sha256="f" * 64, content=b"%PDF", extraction={},
                               method="llm", status="needs_review", created_at=datetime.now(UTC) + timedelta(minutes=1))
        db.add(fixed)
        db.flush()
        cert_id = fixed.id
    url = f"/api/v1/taxes/certificates/{cert_id}/confirm"
    good = {"channel_id": str(row.channel_id), "period": row.period, "tax_withheld": row.ledger_withheld}
    for bad in ({"period": "2026"}, {"period": "2026-Q5"}, {"tax_withheld": -1}):
        assert client.post(url, json={**good, **bad}, headers=h).status_code == 422, bad
    assert client.post(url, json=good, headers=h).status_code == 200
    summary = client.get("/api/v1/taxes/summary").json()
    assert next(r for r in summary if (r["channel_id"], r["period"]) == (good["channel_id"], row.period))["status"] == "ok"


def test_a_certificate_cannot_name_another_shops_channel(client: TestClient, make_seller) -> None:  # type: ignore[no-untyped-def]
    other = build_shop(make_seller("B"), "b@example.com")
    build_shop(make_seller("A"), "a@example.com")
    client.post("/api/v1/auth/login", json={"email": "a@example.com", "password": "pass-1234"})
    r = client.post("/api/v1/taxes/certificates", data={"channel_id": str(other.channel_id)},
                    files={"file": ("x.pdf", b"%PDF-1.4", "application/pdf")},
                    headers={"X-CSRF-Token": client.cookies["kita_csrf"]})
    assert r.status_code == 422
