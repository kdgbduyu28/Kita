from collections.abc import Callable
from datetime import date
from uuid import UUID

from fastapi.testclient import TestClient

from kita.db import seller_session
from kita.demo.reports import BASE_LAYOUTS, render, settlement_rows
from kita.demo.types import GroundTruth
from kita.models import Channel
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


CSV = b"Order ID,Payout Date,Product Price,Net Amount\nA1,2026-11-02,100.00,100.00\n"


def _upload(client: TestClient, h: dict[str, str], channel_id: object, content: bytes = CSV) -> dict:  # type: ignore[type-arg]
    r = client.post("/api/v1/imports", data={"channel_id": str(channel_id)},
                    files={"file": ("x.csv", content, "text/csv")}, headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def test_a_wrong_date_format_can_be_fixed_and_tried_again(
    client: TestClient, make_seller: Callable[[str], UUID]
) -> None:
    shop = build_shop(make_seller("A"), "a@example.com")
    h = {"X-CSRF-Token": _login(client, "a@example.com")}
    imp = _upload(client, h, shop.channel_id, CSV.replace(b"2026-11-02", b"25.11.2026"))
    assert imp["low_confidence"] == ["settled_on"]
    url = f"/api/v1/imports/{imp['id']}/confirm"
    wrong = client.post(url, json=imp["mapping"], headers=h).json()
    assert wrong["status"] == "needs_review" and wrong["error"]
    assert wrong["rejected"][0]["row"] == 2 and wrong["rejected"][0]["order"] == "A1"
    right = client.post(url, json={**imp["mapping"], "date_format": "%d.%m.%Y"}, headers=h).json()
    assert right["status"] == "imported" and right["error"] is None


def test_a_file_sent_to_the_wrong_channel_can_be_moved_until_it_is_imported(
    client: TestClient, make_seller: Callable[[str], UUID]
) -> None:
    shop = build_shop(make_seller("A"), "a@example.com")
    with seller_session(shop.seller_id) as db:
        lazada = Channel(seller_id=shop.seller_id, kind="lazada", display_name="Lazada")
        db.add(lazada)
        db.flush()
        lazada_id = lazada.id
    h = {"X-CSRF-Token": _login(client, "a@example.com")}
    first = _upload(client, h, shop.channel_id)
    moved = _upload(client, h, lazada_id)
    assert (moved["id"], moved["channel_id"], moved["duplicate"]) == (first["id"], str(lazada_id), False)
    client.post(f"/api/v1/imports/{first['id']}/confirm", json=moved["mapping"], headers=h)
    back = _upload(client, h, shop.channel_id)
    assert back["duplicate"] is True and back["channel_id"] == str(lazada_id)
