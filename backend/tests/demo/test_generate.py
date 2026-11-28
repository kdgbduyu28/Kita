from collections import Counter, defaultdict

from kita.demo.anomalies import SHORT_PAYOUT_CENTAVOS
from kita.demo.generate import fingerprint, generate
from kita.demo.types import GroundTruth


def test_generate_is_deterministic(demo_truth: GroundTruth) -> None:
    assert fingerprint(generate(7)) == fingerprint(demo_truth)


def test_one_anomaly_of_each_kind(demo_truth: GroundTruth) -> None:
    kinds = Counter(a.kind for a in demo_truth.anomalies)
    assert kinds == {
        "short_payout": 1,
        "double_shipping_fee": 1,
        "stuck_cod": 1,
        "return_without_refund": 1,
        "combined_deposit": 1,
    }


def test_invariant_holds_except_short_payout(demo_truth: GroundTruth) -> None:
    sums: defaultdict[str, int] = defaultdict(int)
    for e in demo_truth.events:
        if e.payout_id:
            sums[str(e.payout_id)] += e.amount_centavos
    short = next(a.refs["payout_id"] for a in demo_truth.anomalies if a.kind == "short_payout")
    for p in demo_truth.payouts:
        if str(p.id) == short:
            assert sums[short] - p.amount_centavos == SHORT_PAYOUT_CENTAVOS
        else:
            assert sums[str(p.id)] == p.amount_centavos


def test_stuck_cod_and_missing_refund(demo_truth: GroundTruth) -> None:
    refs = {a.kind: a.refs for a in demo_truth.anomalies}
    stuck = refs["stuck_cod"]["order_id"]
    assert all(e.payout_id is None for e in demo_truth.events if str(e.order_id) == stuck)
    no_refund = refs["return_without_refund"]["order_id"]
    assert not any(
        e.type == "refund" for e in demo_truth.events if str(e.order_id) == no_refund
    )


def test_volume_is_about_a_year_of_orders(demo_truth: GroundTruth) -> None:
    assert 7_000 <= len(demo_truth.orders) <= 11_000
    assert len(demo_truth.products) == 40
