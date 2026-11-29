import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi.testclient import TestClient
from sqlalchemy import select

from kita.ai.router import Route
from kita.copilot.agent import answer
from kita.db import seller_session, system_session
from kita.demo.reset import reset_demo
from kita.domain.actions import ActionError, draft_proposal
from kita.models import CopilotMessage, CopilotProposal, ExceptionRow, User
from tests.ai.fakes import FakeProvider

API = "/api/v1"


def step(**kw: object) -> str:
    base = {"kind": "tool", "tool": None, "args_json": None, "answer": None, "citations": []}
    return json.dumps({**base, **kw})


def open_exception(db) -> ExceptionRow:  # type: ignore[no-untyped-def]
    row = db.scalars(select(ExceptionRow).where(ExceptionRow.status == "open")).first()
    assert row is not None
    return row


def add_proposal(seller_id: UUID, kind: str, args: dict[str, object],
                 expires_in: timedelta = timedelta(hours=1)) -> UUID:
    # Users are outside seller scope (the app role can't read them), like in auth.
    with system_session() as sys_db:
        user = sys_db.scalars(select(User).where(User.seller_id == seller_id)).first()
        if user is None:
            user = User(seller_id=seller_id, email=f"{seller_id}@example.test", password_hash="x")
            sys_db.add(user)
            sys_db.flush()
        user_id = user.id
    with seller_session(seller_id) as db:
        msg = CopilotMessage(seller_id=seller_id, user_id=user_id,
                             question="q", answer={}, route="fake", steps=[])
        db.add(msg)
        db.flush()
        p = CopilotProposal(seller_id=seller_id, message_id=msg.id, kind=kind, args=args,
                            summary="s", reason=None,
                            expires_at=datetime.now(UTC) + expires_in)
        db.add(p)
        db.flush()
        return p.id


def test_agent_proposes_only_for_ids_a_tool_returned(db_url: str) -> None:
    seller_id, _ = reset_demo(7)
    with seller_session(seller_id) as db:
        exc = open_exception(db)
        forged = "00000000-0000-0000-0000-000000000000"
        provider = FakeProvider("fake", [
            # Proposing before looking anything up is refused.
            step(tool="propose_action", args_json=json.dumps(
                {"kind": "resolve_exception", "reason": "x",
                 "args": {"exception_id": str(exc.id), "status": "ignored"}})),
            step(tool="open_exceptions", args_json="{}"),
            step(tool="propose_action", args_json=json.dumps(
                {"kind": "resolve_exception", "reason": "seller asked",
                 "args": {"exception_id": str(exc.id), "status": "ignored"}})),
            step(tool="propose_action", args_json=json.dumps(
                {"kind": "delete_everything", "args": {}, "reason": "x"})),
            step(tool="propose_action", args_json=json.dumps(
                {"kind": "resolve_exception", "reason": "x",
                 "args": {"exception_id": forged, "status": "resolved"}})),
            step(kind="answer", answer="I've suggested ignoring it; approve it below.",
                 citations=[f"exception:{exc.id}"]),
        ])
        out = answer(db, "ignore that flag", [Route(provider, "fake")])
        assert [s.ok for s in out.steps] == [False, True, True, False, False]
        assert len(out.proposals) == 1
        assert out.proposals[0].args["exception_id"] == str(exc.id)
        assert exc.title in out.proposals[0].summary
        # Nothing changed: a proposal is only a draft.
        db.refresh(exc)
        assert exc.status == "open"


def test_draft_rejects_bad_args_and_closed_rows(db_url: str) -> None:
    seller_id, _ = reset_demo(7)
    with seller_session(seller_id) as db:
        exc = open_exception(db)
        seen = {f"exception:{exc.id}"}
        for args in ({"exception_id": str(exc.id), "status": "deleted"}, {"status": "ignored"}):
            try:
                draft_proposal(db, "resolve_exception", args, "", seen)
                raise AssertionError("should have refused")
            except ActionError as e:
                assert e.status == 422
        exc.status = "resolved"
        db.flush()
        try:
            draft_proposal(db, "resolve_exception",
                           {"exception_id": str(exc.id), "status": "ignored"}, "", seen)
            raise AssertionError("should have refused")
        except ActionError as e:
            assert e.status == 409


def test_approve_runs_once_then_409(client: TestClient, db_url: str) -> None:
    sid, _ = reset_demo(7)
    with seller_session(sid) as db:
        exc_id = open_exception(db).id
    pid = add_proposal(sid, "resolve_exception",
                       {"exception_id": str(exc_id), "status": "ignored", "note": "known"})
    client.post(f"{API}/auth/demo")
    h = {"X-CSRF-Token": client.cookies["kita_csrf"]}
    r = client.post(f"{API}/copilot/proposals/{pid}/approve", headers=h)
    assert r.status_code == 200 and r.json()["status"] == "approved"
    with seller_session(sid) as db:
        row = db.get(ExceptionRow, exc_id)
        assert row is not None and row.status == "ignored" and row.resolution_note == "known"
    assert client.post(f"{API}/copilot/proposals/{pid}/approve", headers=h).status_code == 409
    assert client.post(f"{API}/copilot/proposals/{pid}/reject", headers=h).status_code == 409


def test_approve_stale_state_fails_cleanly(client: TestClient, db_url: str) -> None:
    sid, _ = reset_demo(7)
    with seller_session(sid) as db:
        exc = open_exception(db)
        exc_id = exc.id
    pid = add_proposal(sid, "resolve_exception", {"exception_id": str(exc_id), "status": "ignored"})
    client.post(f"{API}/auth/demo")
    h = {"X-CSRF-Token": client.cookies["kita_csrf"]}
    # The seller resolved it by hand after the copilot suggested it.
    client.post(f"{API}/exceptions/{exc_id}/resolve", json={"status": "resolved", "note": ""},
                headers=h)
    r = client.post(f"{API}/copilot/proposals/{pid}/approve", headers=h).json()
    assert r["status"] == "failed" and "already resolved" in r["result"]["error"]


def test_share_link_token_shown_once_not_stored(client: TestClient, db_url: str) -> None:
    sid, _ = reset_demo(7)
    pid = add_proposal(sid, "create_share_link", {"label": "BPI", "months": 6, "days": 7,
                                                  "include_forecast": True})
    client.post(f"{API}/auth/demo")
    h = {"X-CSRF-Token": client.cookies["kita_csrf"]}
    r = client.post(f"{API}/copilot/proposals/{pid}/approve", headers=h).json()
    assert r["share_url"] and "/r/" in r["share_url"]
    assert "token" not in (r["result"] or {})
    listed = client.get(f"{API}/copilot/proposals?status=approved").json()
    assert listed[0]["share_url"] is None and "token" not in listed[0]["result"]


def test_expired_and_foreign_proposals(client: TestClient, db_url: str,
                                       make_seller: Callable[[str], UUID]) -> None:
    sid, _ = reset_demo(7)
    old = add_proposal(sid, "rerun_reconciliation", {}, expires_in=timedelta(hours=-1))
    client.post(f"{API}/auth/demo")
    h = {"X-CSRF-Token": client.cookies["kita_csrf"]}
    assert client.post(f"{API}/copilot/proposals/{old}/approve", headers=h).status_code == 410
    assert client.get(f"{API}/copilot/proposals").json() == []

    other = make_seller("Other Shop")
    foreign = add_proposal(other, "rerun_reconciliation", {})
    assert client.post(f"{API}/copilot/proposals/{foreign}/approve", headers=h).status_code == 404
