from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware

from app.api.errors import UnhandledErrorMiddleware, password_busy_handler, validation_error_handler
from app.api.origin import OriginCheckMiddleware
from app.api.rate_limit import rate_limit_handler
from app.api.session_cookie import SessionCookieMiddleware
from app.api.routes import analytics, auth, exercises, health, programmes, progress, workout_sessions
from app.core.config import get_settings
from app.core.rate_limit import RateLimitExceeded, create_auth_rate_limiter
from app.core.security import PasswordHashingBusyError, warm_up_dummy_hash


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    warm_up_dummy_hash()  # no database access at startup
    yield


def create_app() -> FastAPI:
    app = FastAPI(title="Ritma API", version="0.1.0", lifespan=lifespan)
    settings = get_settings()
    origins = settings.allowed_origins
    app.state.rate_limiter = create_auth_rate_limiter(settings)
    app.state.trusted_proxies = settings.trusted_proxy_networks
    # Middleware added first is innermost. Request path:
    #   ServerError -> ... -> CORS -> OriginCheck -> SessionCookie -> UnhandledError -> routes
    # CORS lets the browser read responses (including our generic 500s, which is why
    # UnhandledError sits inside it); the Origin check blocks cross-site unsafe requests.
    # SessionCookie sits just outside UnhandledError so a cookie re-issued by sliding
    # expiry also reaches the browser on error responses, generic 500s included.
    app.add_middleware(UnhandledErrorMiddleware)
    app.add_middleware(SessionCookieMiddleware)
    app.add_middleware(OriginCheckMiddleware, allowed_origins=origins)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Content-Type"],
    )
    app.add_exception_handler(RequestValidationError, validation_error_handler)  # type: ignore[arg-type]
    app.add_exception_handler(RateLimitExceeded, rate_limit_handler)  # type: ignore[arg-type]
    app.add_exception_handler(PasswordHashingBusyError, password_busy_handler)  # type: ignore[arg-type]
    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(exercises.router)
    app.include_router(programmes.router)
    app.include_router(workout_sessions.router)
    app.include_router(progress.router)
    app.include_router(analytics.router)
    return app


app = create_app()
