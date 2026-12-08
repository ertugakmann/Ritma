from typing import Annotated

from fastapi import Depends, Request
from fastapi.responses import JSONResponse

from app.core.client_ip import resolve_client_ip
from app.core.rate_limit import AuthRateLimiter, RateLimitExceeded


def get_rate_limiter(request: Request) -> AuthRateLimiter:
    """The app's single limiter (created in create_app, so no lazy-init race)."""
    return request.app.state.rate_limiter


def get_client_ip(request: Request) -> str:
    peer = request.client.host if request.client else None
    return resolve_client_ip(
        peer, ", ".join(request.headers.getlist("x-forwarded-for")), request.app.state.trusted_proxies
    )


ClientIp = Annotated[str, Depends(get_client_ip)]
RateLimiter = Annotated[AuthRateLimiter, Depends(get_rate_limiter)]


def limit_registration(limiter: RateLimiter, ip: ClientIp) -> None:
    """Dependency for the future register route. (Login needs the email from the body,
    so that route calls `limiter.check_login(ip, email)` itself, before verifying.)"""
    limiter.check_register(ip)


async def rate_limit_handler(_request: Request, exc: RateLimitExceeded) -> JSONResponse:
    """429 with a generic message: no key, email or IP is echoed back."""
    return JSONResponse(
        {"detail": "Too many requests. Please try again later.", "retry_after_seconds": exc.retry_after},
        status_code=429,
        headers={"Retry-After": str(exc.retry_after)},
    )
