from datetime import UTC, datetime
from typing import Annotated

from fastapi import Depends, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.session_cookie import REFRESHED_SESSION_COOKIE
from app.core.config import Settings, get_settings
from app.core.security import hash_token
from app.core.sessions import SESSION_COOKIE_NAME, SESSION_TTL, looks_like_token
from app.db.session import get_db
from app.models import AuthSession, User

DbSession = Annotated[Session, Depends(get_db)]


def set_session_cookie(response: Response, token: str, settings: Settings) -> None:
    """Put the raw token in the cookie, and nowhere else.

    Host-only (no Domain), HttpOnly, SameSite=Lax. Secure unless the environment is
    explicitly "development".
    """
    response.set_cookie(
        SESSION_COOKIE_NAME,
        token,
        max_age=int(SESSION_TTL.total_seconds()),
        path="/",
        secure=settings.session_cookie_secure,
        httponly=True,
        samesite="lax",
    )


def delete_session_cookie(response: Response, settings: Settings) -> None:
    """Expire the cookie. Name, Path, SameSite, HttpOnly, Secure and the absent Domain must
    match how it was set, or browsers keep the old cookie."""
    response.delete_cookie(
        SESSION_COOKIE_NAME,
        path="/",
        secure=settings.session_cookie_secure,
        httponly=True,
        samesite="lax",
    )


def session_cookie_header(token: str, settings: Settings) -> bytes:
    """The exact Set-Cookie value set_session_cookie produces, for SessionCookieMiddleware."""
    carrier = Response()
    set_session_cookie(carrier, token, settings)
    [value] = [value for name, value in carrier.raw_headers if name == b"set-cookie"]
    return value


def _unauthenticated() -> HTTPException:
    # One message for every failure, so a caller can't tell why a token was refused.
    return HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated")


def get_current_user(
    request: Request,
    db: DbSession,
    settings: Annotated[Settings, Depends(get_settings)],
) -> User:
    """The signed-in user for protected routes, or 401.

    Sliding expiry: once less than half of the 30 days is left, the session is extended
    to a full 30 days and the cookie is re-issued (the browser would otherwise drop it at
    the old time). Fresh sessions cause no database write at all.

    The re-issued cookie is recorded on request.state, and SessionCookieMiddleware adds
    it to the response, whatever that response turns out to be (errors included).
    """
    token = request.cookies.get(SESSION_COOKIE_NAME)
    if not looks_like_token(token):
        raise _unauthenticated()
    auth_session = db.scalar(select(AuthSession).where(AuthSession.token_hash == hash_token(token)))
    if auth_session is None:
        raise _unauthenticated()
    if auth_session.expires_at <= datetime.now(UTC):  # never extend an expired session
        db.delete(auth_session)
        db.commit()  # the only write here; an HTTP error would otherwise roll it back
        raise _unauthenticated()
    now = datetime.now(UTC)
    if auth_session.expires_at - now < SESSION_TTL / 2:
        auth_session.expires_at = now + SESSION_TTL
        db.commit()  # recorded only once the extension is permanent
        setattr(request.state, REFRESHED_SESSION_COOKIE, session_cookie_header(token, settings))
    user = db.get(User, auth_session.user_id)
    if user is None:  # the FK cascade makes this unreachable; fail closed anyway
        raise _unauthenticated()
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]
