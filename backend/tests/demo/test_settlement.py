from collections import Counter, defaultdict
from datetime import date

from hypothesis import given, settings
from hypothesis import strategies as st

from kita.demo.settlement import withholding_amount
from tests.demo.conftest import small_world


@settings(max_examples=15, deadline=None)
@given(st.integers(0, 50))
def test_payout_equals_sum_of_linked_events(seed: int) -> None:
    *_, events, payouts, _ = small_world(seed)
    by_payout: defaultdict[object, int] = defaultdict(int)
    for e in events:
        if e.payout_id:
            by_payout[e.payout_id] += e.amount_centavos
    assert payouts
    assert all(by_payout[p.id] == p.amount_centavos > 0 for p in payouts)


def test_withholding_matches_rule() -> None:
    # gross 100000, seller voucher 5000 → base 95000 × 0.5 = 47500 × 0.01 = 475
    assert withholding_amount(100_000, 5_000, date(2026, 5, 1)) == -475


def test_shopify_has_no_withholding_or_commission() -> None:
    channels, _, orders, _, events, *_ = small_world(6)
    shopify = next(c.id for c in channels if c.kind == "shopify")
    types = {e.type for e in events if e.channel_id == shopify}
    assert "withholding_tax" not in types and "commission" not in types
    assert "sale" in types


def test_returned_order_nets_to_minus_fees_and_shipping() -> None:
    *_, orders, _, events, _, _ = small_world(7)
    returned = [o for o in orders if o.status == "returned"]
    assert returned
    for o in returned:
        evs = [e for e in events if e.order_id == o.id]
        net = sum(e.amount_centavos for e in evs)
        fees = sum(
            e.amount_centavos for e in evs
            if e.type in ("commission", "transaction_fee", "withholding_tax", "shipping_fee_charged",
                          "shipping_subsidy", "return_shipping")
        )
        assert net == fees < 0


def test_every_payout_has_one_matching_deposit() -> None:
    *_, payouts, deposits = small_world(8)
    by_key = Counter(d.external_key for d in deposits)
    amounts = {d.external_key: d.amount_centavos for d in deposits}
    for p in payouts:
        assert by_key[f"dep:{p.external_id}"] == 1
        assert amounts[f"dep:{p.external_id}"] == p.amount_centavos


def test_external_keys_unique_per_channel() -> None:
    *_, events, _, _ = small_world(9)
    keys = Counter((e.channel_id, e.external_key) for e in events)
    assert max(keys.values()) == 1
