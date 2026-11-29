from datetime import date

from fastapi.testclient import TestClient
from sqlalchemy import select

from kita.ai.extract_2307 import Field2307, Raw2307, normalize, pdf_text
from kita.db import seller_session
from kita.demo.certificates import CertificateFacts, render_certificate
from kita.demo.reset import reset_demo
from kita.domain.withholding import quarter_bounds, quarter_of, withholding_summary
from kita.models.recon import ExceptionRow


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
