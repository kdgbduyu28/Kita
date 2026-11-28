from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from kita.demo.reset import reset_demo
from kita.demo.types import GroundTruth


def _counts(db_url: str) -> dict[str, int]:
    eng = create_engine(db_url)
    out = {}
    with eng.connect() as c:
        for t in ("channels", "orders", "order_lines", "payouts", "money_events", "bank_transactions"):
            out[t] = c.execute(text(f"select count(*) from kita.{t}")).scalar_one()
        out["event_sum"] = c.execute(
            text("select coalesce(sum(amount_centavos), 0) from kita.money_events")
        ).scalar_one()
    eng.dispose()
    return out


def test_reset_matches_ground_truth_and_is_repeatable(
    db_url: str, demo_truth: GroundTruth, client: TestClient
) -> None:
    reset_demo(7)
    first = _counts(db_url)
    assert first["orders"] == len(demo_truth.orders)
    assert first["money_events"] == len(demo_truth.events)
    assert first["payouts"] == len(demo_truth.payouts)
    assert first["bank_transactions"] == len(demo_truth.bank_txns)
    assert first["event_sum"] == sum(e.amount_centavos for e in demo_truth.events)

    assert client.post("/api/v1/auth/demo").status_code == 204
    assert client.get("/api/v1/auth/me").json()["seller"]["slug"] == "lakbay-bags"

    reset_demo(7)
    assert _counts(db_url) == first
    # The old demo session was deleted with the old user: a clean 401, not a 500.
    assert client.get("/api/v1/auth/me").status_code == 401
    assert client.post("/api/v1/auth/demo").status_code == 204
