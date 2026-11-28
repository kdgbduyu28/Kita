from collections.abc import Callable
from datetime import date
from uuid import UUID

from fastapi.testclient import TestClient

from kita.demo.reports import BASE_LAYOUTS, render, settlement_rows
from kita.demo.types import GroundTruth
from tests.factories import build_shop


def _login(client: TestClient, email: str) -> str:
    client.post("/api/v1/auth/login", json={"email": email, "password": "pass-1234"})
    return client.cookies["kita_csrf"]


def test_upload_known_layout_then_confirm_and_dedupe(
    client: TestClient, make_seller: Callable[[str], UUID], demo_truth: GroundTruth
) -> None:
    shop = build_shop(make_seller("A"), "a@example.com")
    csrf = _login(client, "a@example.com")
    content = render(settlement_rows(demo_truth, "shopee", date(2026, 11, 1)), BASE_LAYOUTS["shopee"])
    h = {"X-CSRF-Token": csrf}
    r = client.post("/api/v1/imports", data={"channel_id": str(shop.channel_id)},
                    files={"file": ("shopee.csv", content, "text/csv")}, headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "ready" and body["mapping"]["method"] == "known"

    done = client.post(f"/api/v1/imports/{body['id']}/confirm", json=body["mapping"], headers=h).json()
    assert done["status"] == "imported" and done["rows_rejected"] == 0
    assert done["rows_imported"] == body["rows_total"]

    again = client.post("/api/v1/imports", data={"channel_id": str(shop.channel_id)},
                        files={"file": ("shopee.csv", content, "text/csv")}, headers=h).json()
    assert again["duplicate"] is True and again["id"] == body["id"]


def test_upload_needs_csrf_and_rejects_big_files(client: TestClient, make_seller: Callable[[str], UUID]) -> None:
    shop = build_shop(make_seller("A"), "a@example.com")
    csrf = _login(client, "a@example.com")
    r = client.post("/api/v1/imports", data={"channel_id": str(shop.channel_id)}, files={"file": ("x.csv", b"a,b", "text/csv")})
    assert r.status_code == 403
    big = b"x" * (5 * 1024 * 1024 + 10)
    r = client.post("/api/v1/imports", data={"channel_id": str(shop.channel_id)},
                    files={"file": ("x.csv", big, "text/csv")}, headers={"X-CSRF-Token": csrf})
    assert r.status_code == 413


def test_unreadable_file_is_422(client: TestClient, make_seller: Callable[[str], UUID]) -> None:
    shop = build_shop(make_seller("A"), "a@example.com")
    csrf = _login(client, "a@example.com")
    r = client.post("/api/v1/imports", data={"channel_id": str(shop.channel_id)},
                    files={"file": ("x.csv", b"1,2\n3,4\n", "text/csv")}, headers={"X-CSRF-Token": csrf})
    assert r.status_code == 422


def test_demo_user_cannot_upload_real_files(client: TestClient, make_seller: Callable[[str], UUID]) -> None:
    from kita.demo.reset import reset_demo

    reset_demo(7)
    client.post("/api/v1/auth/demo")
    csrf = client.cookies["kita_csrf"]
    ch = next(c for c in client.get("/api/v1/channels").json() if c["kind"] == "shopee")
    r = client.post("/api/v1/imports", data={"channel_id": ch["id"]},
                    files={"file": ("x.csv", b"a,b,c,d\n", "text/csv")}, headers={"X-CSRF-Token": csrf})
    assert r.status_code == 403
