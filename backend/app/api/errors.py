import logging
import traceback

from fastapi import Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.security import PasswordHashingBusyError

logger = logging.getLogger(__name__)


async def validation_error_handler(_request: Request, exc: RequestValidationError) -> JSONResponse:
    """422 with field locations and messages only.

    FastAPI's default also echoes each error's `input` (e.g. the submitted password)
    and `ctx`, so build the detail from the safe keys instead.
    """
    detail = [{"loc": e["loc"], "msg": e["msg"], "type": e["type"]} for e in exc.errors()]
    return JSONResponse({"detail": detail}, status_code=status.HTTP_422_UNPROCESSABLE_CONTENT)


async def password_busy_handler(_request: Request, _exc: PasswordHashingBusyError) -> JSONResponse:
    """503 when too many password hashes are running; nothing internal is revealed."""
    return JSONResponse(
        {"detail": "Service temporarily busy. Please try again shortly."},
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        headers={"Retry-After": "5"},
    )


class UnhandledErrorMiddleware:
    """Turns any unexpected application exception into a generic JSON 500.

    Starlette sends unhandled exceptions to ServerErrorMiddleware, the OUTERMOST layer,
    so that 500 would skip CORS and the browser would report a network error. This sits
    inside CORS, so its 500 gets the normal CORS headers for allowed origins.

    Only `Exception` is caught: asyncio.CancelledError, KeyboardInterrupt and SystemExit
    derive from BaseException and pass through. If the response has already started we
    can't send another one, so the error is re-raised for the outer layers.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        response_started = False

        async def tracking_send(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, receive, tracking_send)
        except Exception as exc:
            _log_unhandled(scope, exc)
            if response_started:
                raise
            response = JSONResponse(
                {"detail": "Internal server error"}, status_code=status.HTTP_500_INTERNAL_SERVER_ERROR
            )
            await response(scope, receive, send)


def _log_unhandled(scope: Scope, exc: Exception) -> None:
    """Log what is safe: the exception TYPE, the route and where it was raised.

    Never the message (it can hold SQL, emails or hashes), the query string, headers,
    cookies or the body, and no traceback (it renders the message).
    """
    frame = traceback.extract_tb(exc.__traceback__)[-1] if exc.__traceback__ else None
    where = f"{frame.filename}:{frame.lineno} in {frame.name}" if frame else "unknown"
    logger.error(
        "Unhandled %s on %s %s (raised at %s)", type(exc).__name__, scope["method"], scope["path"], where
    )
