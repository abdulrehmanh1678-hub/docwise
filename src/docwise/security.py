"""Owner sessions, rate limits, request size limits and response headers."""

import hashlib
import hmac
import time
from collections import OrderedDict, deque
from collections.abc import Callable
from threading import Lock

from starlette.datastructures import MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

SESSION_SECONDS = 12 * 3600


class Sessions:
    """Signed, expiring owner sessions. Changing the password ends all of them."""

    def __init__(self, secret: str, password: str) -> None:
        self._password = password
        self._key = hashlib.sha256(f"{secret}\0{password}".encode()).digest()

    def check_password(self, given: str) -> bool:
        return bool(self._password) and hmac.compare_digest(given.encode(), self._password.encode())

    def start(self, now: float | None = None) -> str:
        expires = str(int((time.time() if now is None else now) + SESSION_SECONDS))
        return f"{expires}.{self._sign(expires)}"

    def valid(self, token: str | None, now: float | None = None) -> bool:
        if not self._password or not token or not token.isascii():
            return False
        expires, _, signature = token.partition(".")
        if not hmac.compare_digest(signature, self._sign(expires)):
            return False
        return int(expires) > (time.time() if now is None else now)

    def _sign(self, expires: str) -> str:
        return hmac.new(self._key, expires.encode(), hashlib.sha256).hexdigest()


class RateLimit:
    """At most `limit` calls per `seconds` for each visitor, counted in this process."""

    def __init__(self, limit: int, seconds: float, clock: Callable[[], float] = time.monotonic) -> None:
        self.limit, self.seconds, self.clock = limit, seconds, clock
        self._calls: OrderedDict[str, deque[float]] = OrderedDict()
        self._lock = Lock()

    def wait(self, who: str) -> int:
        """0 when the call may go ahead, otherwise the seconds until the next one may."""
        now = self.clock()
        with self._lock:
            calls = self._calls.setdefault(who, deque())
            self._calls.move_to_end(who)
            while calls and calls[0] <= now - self.seconds:
                calls.popleft()
            if len(calls) >= self.limit:
                return int(calls[0] + self.seconds - now) + 1
            calls.append(now)
            while len(self._calls) > 10_000:
                self._calls.popitem(last=False)
        return 0


class Guard:
    """Refuses oversized bodies before anything reads them, and adds security headers to every response."""

    def __init__(self, app: ASGIApp, *, upload_bytes: int, embed_origins: tuple[str, ...]) -> None:
        self.app, self.upload_bytes = app, upload_bytes
        self.ancestors = " ".join(("'self'", *embed_origins))

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path: str = scope["path"]
        owner = path.startswith(("/owner", "/api/owner"))

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                ancestors = "'none'" if owner else self.ancestors
                headers["Content-Security-Policy"] = (
                    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
                    "connect-src 'self'; form-action 'self'; base-uri 'none'; "
                    f"frame-ancestors {ancestors}"
                )
                headers["X-Content-Type-Options"] = "nosniff"
                headers["Referrer-Policy"] = "same-origin"
                headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
                if owner or path.startswith("/api/"):
                    headers["Cache-Control"] = "no-store"
            await send(message)

        limit = self.upload_bytes if path == "/api/owner/documents" else 16 * 1024
        body = await self._body(scope, receive, limit)
        if body is None:
            megabytes = limit / (1024 * 1024)
            size = f"{megabytes:.0f} MB" if megabytes >= 1 else "16 KB"
            refusal = JSONResponse({"detail": f"This is too large. The limit is {size}."}, 413)
            refusal.headers["Connection"] = "close"
            await refusal(scope, receive, send_with_headers)
            return

        sent = False

        async def replay() -> Message:
            nonlocal sent
            if sent:
                return await receive()
            sent = True
            return {"type": "http.request", "body": body, "more_body": False}

        await self.app(scope, replay, send_with_headers)

    @staticmethod
    async def _body(scope: Scope, receive: Receive, limit: int) -> bytes | None:
        headers = dict(scope["headers"])
        length = headers.get(b"content-length", b"")
        if length.isdigit() and int(length) > limit:
            return None
        if not length and b"transfer-encoding" not in headers:
            return b""
        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return bytes(body)
            body += message.get("body", b"")
            if len(body) > limit:
                return None
            if not message.get("more_body"):
                return bytes(body)
