from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, EmailStr
from sqlalchemy import func, select

from kita.auth import limits
from kita.auth.deps import Principal, current_principal
from kita.auth.limits import client_ip
from kita.auth.passwords import verify_password
from kita.auth.sessions import (
    CSRF_COOKIE,
    DEMO_SESSION_TTL,
    SESSION_COOKIE,
    SESSION_TTL,
    create_session,
    delete_session,
)
from kita.auth.turnstile import verify_turnstile
from kita.config import get_settings
from kita.db import system_session
from kita.models import Seller, User

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginIn(BaseModel):
    email: EmailStr
    password: str
    turnstile_token: str | None = None


class SellerOut(BaseModel):
    id: str
    name: str
    slug: str


class MeOut(BaseModel):
    user_id: str
    email: str
    is_demo: bool
    seller: SellerOut


def _set_cookies(response: Response, raw: str, csrf: str, max_age: int) -> None:
    secure = get_settings().cookie_secure
    response.set_cookie(
        SESSION_COOKIE, raw, max_age=max_age, httponly=True, secure=secure, samesite="lax", path="/"
    )
    response.set_cookie(
        CSRF_COOKIE, csrf, max_age=max_age, httponly=False, secure=secure, samesite="lax", path="/"
    )


# Failed sign-ins, counted per email and per IP over limits.WINDOW (15 minutes).
LOGIN_CAPTCHA_AFTER = 3
LOGIN_LOCK_AFTER = 5


@router.post("/login", status_code=204)
def login(body: LoginIn, request: Request, response: Response) -> None:
    email = body.email.lower()
    ip = client_ip(request)
    with system_session() as db:
        failures = max(limits.count(db, "login_email", email), limits.count(db, "login_ip", ip))
    if failures >= LOGIN_LOCK_AFTER:
        raise limits.too_many("too many failed sign-ins; wait 15 minutes and try again")
    if failures >= LOGIN_CAPTCHA_AFTER:
        verify_turnstile(body.turnstile_token, ip or None)
    with system_session() as db:
        user = db.scalar(select(User).where(func.lower(User.email) == email))
        ok = False
        if user is None or not verify_password(user.password_hash, body.password):
            limits.hit(db, "login_email", email)
            limits.hit(db, "login_ip", ip)
        else:
            ok = True
            # Only the account's own counter resets: clearing the IP's would let someone with
            # one working account wipe their address's record between guesses at others.
            limits.clear(db, "login_email", email)
            raw, csrf = create_session(db, user.id, SESSION_TTL)
    if not ok:
        # Same answer for unknown email and wrong password.
        raise HTTPException(401, "wrong email or password")
    _set_cookies(response, raw, csrf, int(SESSION_TTL.total_seconds()))


@router.post("/demo", status_code=204)
def demo(response: Response) -> None:
    with system_session() as db:
        user = db.scalar(select(User).where(User.email == get_settings().demo_user_email))
        if user is None:
            raise HTTPException(503, "demo not seeded")
        raw, csrf = create_session(db, user.id, DEMO_SESSION_TTL)
    _set_cookies(response, raw, csrf, int(DEMO_SESSION_TTL.total_seconds()))


@router.post("/logout", status_code=204)
def logout(response: Response, principal: Annotated[Principal, Depends(current_principal)]) -> None:
    with system_session() as db:
        delete_session(db, principal.raw_token)
    response.delete_cookie(SESSION_COOKIE, path="/")
    response.delete_cookie(CSRF_COOKIE, path="/")


@router.get("/me")
def me(principal: Annotated[Principal, Depends(current_principal)]) -> MeOut:
    user = principal.user
    with system_session() as db:
        seller = db.get(Seller, user.seller_id)
    if seller is None:
        raise HTTPException(401, "not signed in")
    return MeOut(
        user_id=str(user.id),
        email=user.email,
        is_demo=user.is_demo,
        seller=SellerOut(id=str(seller.id), name=seller.name, slug=seller.slug),
    )
