from uuid import uuid4

import httpx
import respx

from kita.api.schemas import OverviewOut
from kita.api.xero import _centavos, usable
from kita.connectors.xero import XeroClient, check_state, month_journal, parse_xero_date, sign_state


def _overview() -> OverviewOut:
    return OverviewOut(month="2026-11", gross_sales=200_000, seller_vouchers=-5_000, commission=-4_000,
                       fees=-1_120, shipping=-9_500, refunds=-2_000, withholding=-475, other=0,
                       net=177_905, received=0, owed_by_channel=[], latest_month_with_data="2026-11")


def test_journal_balances_and_is_draft() -> None:
    j = month_journal(_overview(), {}, "November 2026")
    assert j["Status"] == "DRAFT" and j["Date"] == "2026-11-30"
    assert round(sum(x["LineAmount"] for x in j["JournalLines"]), 2) == 0
    clearing = j["JournalLines"][-1]
    assert clearing["AccountCode"] == "610" and clearing["LineAmount"] == 1779.05
    assert j["JournalLines"][0]["LineAmount"] == -2000.0  # sales credited


def test_state_is_bound_to_seller() -> None:
    a, b = uuid4(), uuid4()
    s = sign_state(a)
    assert check_state(s, a) and not check_state(s, b) and not check_state("x.y.z", a)


def test_xero_dates() -> None:
    assert str(parse_xero_date("/Date(1764374400000+0000)/")) == "2025-11-29"
    assert str(parse_xero_date("2026-11-20T00:00:00")) == "2026-11-20"


@respx.mock
def test_expired_token_refreshes_before_posting() -> None:
    respx.post("https://identity.xero.com/connect/token").mock(return_value=httpx.Response(
        200, json={"access_token": "new", "refresh_token": "r2", "expires_in": 1800}))
    route = respx.post("https://api.xero.com/api.xro/2.0/ManualJournals").mock(
        return_value=httpx.Response(200, json={"ManualJournals": [{"ManualJournalID": "mj-1"}]}))
    c = XeroClient({"access_token": "old", "refresh_token": "r1", "expires_at": "2020-01-01T00:00:00+00:00",
                    "tenant_id": "t-1"})
    assert c.post_journal(month_journal(_overview(), {}, "Nov")) == "mj-1"
    assert c.refreshed and c.creds["refresh_token"] == "r2"
    assert route.calls[0].request.headers["authorization"] == "Bearer new"
    assert route.calls[0].request.headers["xero-tenant-id"] == "t-1"


def test_bank_amounts_are_exact_and_only_real_pesos_count() -> None:
    assert [_centavos(v) for v in (1204.35, "0.29", 1.005)] == [120_435, 29, 101]
    assert usable({"Status": "AUTHORISED", "CurrencyCode": "PHP"}) and usable({})
    assert not usable({"Status": "DELETED"}) and not usable({"CurrencyCode": "USD"})
