"""Server-side login sessions: creation with a per-user cap, and lookup by raw token.

Only the SHA-256 hash of a token is ever stored (see security.hash_token).
"""
import re
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.security import hash_token, new_token
from app.models import AuthSession, User

SESSION_COOKIE_NAME = "ritma_session"
SESSION_TTL = timedelta(days=30)
MAX_ACTIVE_SESSIONS = 10

# What new_token() produces. Anything else can't be one of ours: skip the lookup.
_TOKEN_SHAPE = re.compile(r"[A-Za-z0-9_-]{43}")


def looks_like_token(value: str | None) -> bool:
    return value is not None and _TOKEN_SHAPE.fullmatch(value) is not None


def create_session(db: Session, user_id: int) -> str:
    """Add a session for the user and return the RAW token (the caller puts it in a cookie).

    Doesn't commit: the caller's transaction decides. Enforces MAX_ACTIVE_SESSIONS:
    expired sessions are removed first and don't count, then the oldest active ones
    (by created_at, then id) are removed so the new one fits.
    """
    now = datetime.now(UTC)
    # Lock the user row so two simultaneous logins can't both read "9 sessions".
    db.execute(select(User.id).where(User.id == user_id).with_for_update()).one()
    db.execute(delete(AuthSession).where(AuthSession.user_id == user_id, AuthSession.expires_at <= now))
    active = db.scalars(
        select(AuthSession.id)
        .where(AuthSession.user_id == user_id)
        .order_by(AuthSession.created_at, AuthSession.id)
    ).all()
    excess = len(active) - (MAX_ACTIVE_SESSIONS - 1)
    if excess > 0:
        db.execute(delete(AuthSession).where(AuthSession.id.in_(active[:excess])))
    token = new_token()
    db.add(AuthSession(user_id=user_id, token_hash=hash_token(token), expires_at=now + SESSION_TTL))
    db.flush()
    return token


def delete_session_by_token(db: Session, token: str | None) -> None:
    """Remove the session a raw token refers to. Unknown or malformed tokens are ignored."""
    if looks_like_token(token):
        db.execute(delete(AuthSession).where(AuthSession.token_hash == hash_token(token)))
