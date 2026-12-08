from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.api.deps import CurrentUser, DbSession, delete_session_cookie, set_session_cookie
from app.api.rate_limit import ClientIp, RateLimiter, limit_registration
from app.core.config import Settings, get_settings
from app.core.security import hash_password, verify_dummy_password, verify_password
from app.core.sessions import SESSION_COOKIE_NAME, create_session, delete_session_by_token
from app.models import User
from app.schemas.auth import LoginRequest, RegisterRequest, UserResponse

router = APIRouter(prefix="/auth", tags=["auth"])

EMAIL_INDEX = "uq_users_email_lower"


def _is_duplicate_email(exc: IntegrityError) -> bool:
    diag = getattr(exc.orig, "diag", None)
    return getattr(diag, "constraint_name", None) == EMAIL_INDEX


@router.post(
    "/register",
    status_code=status.HTTP_201_CREATED,
    response_model=UserResponse,
    dependencies=[Depends(limit_registration)],  # rate limit first: before any Argon2 work
)
def register(
    body: RegisterRequest,
    request: Request,
    response: Response,
    db: DbSession,
    settings: Annotated[Settings, Depends(get_settings)],
) -> User:
    password_hash = hash_password(body.password)  # may raise PasswordHashingBusyError -> 503
    user = User(email=body.email, password_hash=password_hash, timezone=body.timezone)
    db.add(user)
    try:
        db.flush()  # the unique index, not a prior SELECT, decides duplicates
    except IntegrityError as exc:
        db.rollback()
        if _is_duplicate_email(exc):
            raise HTTPException(status.HTTP_409_CONFLICT, "Could not create the account") from None
        raise
    # Session fixation: drop whatever session the browser presented, then issue a new token.
    delete_session_by_token(db, request.cookies.get(SESSION_COOKIE_NAME))
    token = create_session(db, user.id)
    db.commit()  # user and first session become permanent together, or not at all
    set_session_cookie(response, token, settings)
    return user


@router.post("/login", response_model=UserResponse)
def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    db: DbSession,
    settings: Annotated[Settings, Depends(get_settings)],
    limiter: RateLimiter,
    ip: ClientIp,
) -> User:
    # Both login limits first: before the database and before any Argon2 work, dummy included.
    limiter.check_login(ip, body.email)
    # An incoming session cookie is deliberately never read for identity here.
    user = db.scalar(select(User).where(func.lower(User.email) == body.email))
    if user is None:
        verify_dummy_password(body.password)  # same Argon2 cost as a real check
        raise _invalid_credentials()
    if not verify_password(body.password, user.password_hash):
        raise _invalid_credentials()
    # Success: retire the session the browser presented (fixation), then issue a new one.
    delete_session_by_token(db, request.cookies.get(SESSION_COOKIE_NAME))
    token = create_session(db, user.id)
    db.commit()
    set_session_cookie(response, token, settings)
    return user


def _invalid_credentials() -> HTTPException:
    # Identical for an unknown email and a wrong password.
    return HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid email or password")


@router.get("/me", response_model=UserResponse)
def me(user: CurrentUser) -> User:
    # Sliding expiry (and its re-issued cookie) is handled inside get_current_user. The
    # cookie rides on the injected response, which FastAPI merges because we return data,
    # not our own Response object.
    return user


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
def logout(
    request: Request,
    db: DbSession,
    settings: Annotated[Settings, Depends(get_settings)],
) -> Response:
    """Revoke the presented session. Idempotent: no valid session needed, so an expired,
    unknown or malformed cookie is still cleared. The cookie only locates the row to delete."""
    delete_session_by_token(db, request.cookies.get(SESSION_COOKIE_NAME))
    db.commit()  # if this fails we raise (500) and do NOT claim success or clear the cookie
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    delete_session_cookie(response, settings)
    return response
