from collections.abc import Awaitable, Callable

from fastapi import Request, Response
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.types import ASGIApp

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}  # everything else needs an allowed Origin


class OriginCheckMiddleware(BaseHTTPMiddleware):
    """CSRF defence for cookie auth: every method except GET, HEAD and OPTIONS must
    carry exactly one Origin header, equal to an allowed origin.

    This is separate from CORS, which only tells browsers what they may read. Browsers
    always send one Origin on state-changing requests, so a missing or repeated one
    (or a Referer) is not trusted. CORS preflights are OPTIONS and handled before this.
    """

    def __init__(self, app: ASGIApp, allowed_origins: list[str]) -> None:
        super().__init__(app)
        self.allowed_origins = frozenset(allowed_origins)

    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        if request.method not in SAFE_METHODS:
            origins = request.headers.getlist("origin")
            if len(origins) != 1 or origins[0] not in self.allowed_origins:
                return JSONResponse({"detail": "Origin not allowed"}, status_code=403)
        return await call_next(request)
