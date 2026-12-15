from collections.abc import Mapping

from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send


class _RequestBodyTooLarge(HTTPException):
    def __init__(self) -> None:
        super().__init__(status_code=413, detail="request_body_too_large")


def _content_length(scope: Scope) -> int | None:
    values = [
        value
        for name, value in scope.get("headers", [])
        if name.lower() == b"content-length"
    ]
    if not values:
        return None

    parts = [part.strip() for value in values for part in value.split(b",")]
    if not parts or any(not part or not part.isdigit() for part in parts):
        raise ValueError("invalid_content_length")
    try:
        lengths = [int(part) for part in parts]
    except ValueError as exc:
        raise ValueError("invalid_content_length") from exc
    if len(set(lengths)) != 1:
        raise ValueError("invalid_content_length")
    return lengths[0]


class RequestBodyLimitMiddleware:
    """Reject HTTP bodies before framework parsers can buffer unbounded input."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        max_bytes: int,
        route_limits: Mapping[tuple[str, str], int] | None = None,
    ) -> None:
        if type(max_bytes) is not int or max_bytes <= 0:
            raise ValueError("max_bytes_must_be_positive")
        normalized_limits: dict[tuple[str, str], int] = {}
        for (method, path), limit in (route_limits or {}).items():
            if type(limit) is not int or limit <= 0:
                raise ValueError("route_limit_must_be_positive")
            normalized_limits[(method.upper(), path)] = min(limit, max_bytes)

        self.app = app
        self.max_bytes = max_bytes
        self.route_limits = normalized_limits

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        limit = self.route_limits.get(
            (scope.get("method", "").upper(), scope.get("path", "")),
            self.max_bytes,
        )
        try:
            declared_length = _content_length(scope)
        except ValueError:
            await self._reject(scope, receive, send, 400, "invalid_content_length")
            return
        if declared_length is not None and declared_length > limit:
            await self._reject(scope, receive, send, 413, "request_body_too_large")
            return

        received = 0
        response_started = False

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    raise _RequestBodyTooLarge
            return message

        async def tracked_send(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracked_send)
        except _RequestBodyTooLarge:
            if response_started:
                raise
            await self._reject(scope, receive, send, 413, "request_body_too_large")

    @staticmethod
    async def _reject(
        scope: Scope,
        receive: Receive,
        send: Send,
        status_code: int,
        detail: str,
    ) -> None:
        response = JSONResponse(status_code=status_code, content={"detail": detail})
        await response(scope, receive, send)
