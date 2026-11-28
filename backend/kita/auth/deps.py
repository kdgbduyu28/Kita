from collections.abc import Iterator
from dataclasses import dataclass
from typing import Annotated

from fastapi import Cookie, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from kita.auth.sessions import CSRF_HEADER, SESSION_COOKIE, resolve_session
from kita.db import seller_session, system_session
from kita.models import AuthSession, User

UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


@dataclass(frozen=True)
class Principal:
    user: User
    session: AuthSession
    raw_token: str


def current_principal(
    request: Request,
    kita_session: Annotated[str | None, Cookie(alias=SESSION_COOKIE)] = None,
) -> Principal:
    if not kita_session:
        raise HTTPException(401, "not signed in")
    with system_session() as db:
        found = resolve_session(db, kita_session)
    if found is None:
        raise HTTPException(401, "not signed in")
    user, session = found
    if request.method in UNSAFE_METHODS and request.headers.get(CSRF_HEADER) != session.csrf_token:
        raise HTTPException(403, "missing or invalid CSRF token")
    return Principal(user=user, session=session, raw_token=kita_session)


def current_user(principal: Annotated[Principal, Depends(current_principal)]) -> User:
    return principal.user


def seller_db(user: Annotated[User, Depends(current_user)]) -> Iterator[Session]:
    with seller_session(user.seller_id) as db:
        yield db


SellerDB = Annotated[Session, Depends(seller_db)]
CurrentUser = Annotated[User, Depends(current_user)]
