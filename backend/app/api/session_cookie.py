from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.sessions import SESSION_COOKIE_NAME

# request.state key: the complete Set-Cookie value get_current_user re-issued, if any.
REFRESHED_SESSION_COOKIE = "refreshed_session_cookie"

_SET_COOKIE = b"set-cookie"
_SESSION_PREFIX = f"{SESSION_COOKIE_NAME}=".encode("latin-1")


class SessionCookieMiddleware:
    """Puts the session cookie re-issued by sliding expiry on EVERY response.

    get_current_user extends a session in the database and records the new cookie on
    request.state. Headers set on FastAPI's injected response are only kept on successful
    responses, so a request that extends the session and then fails (403, 404, 409, 422,
    500) would leave the browser with the old expiry. This adds the cookie to whatever
    response is sent, unless the response already sets the session cookie itself.

    It must sit OUTSIDE UnhandledErrorMiddleware so its generic 500s are covered too.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        # request.state is this dict; creating it here guarantees we share it with the app.
        state = scope.setdefault("state", {})

        async def send_with_cookie(message: Message) -> None:
            if message["type"] == "http.response.start":
                cookie = state.get(REFRESHED_SESSION_COOKIE)
                headers = list(message.get("headers", []))
                if cookie is not None and not _sets_session_cookie(headers):
                    message = {**message, "headers": [*headers, (_SET_COOKIE, cookie)]}
            await send(message)

        await self.app(scope, receive, send_with_cookie)


def _sets_session_cookie(headers: list[tuple[bytes, bytes]]) -> bool:
    return any(name.lower() == _SET_COOKIE and value.startswith(_SESSION_PREFIX) for name, value in headers)
