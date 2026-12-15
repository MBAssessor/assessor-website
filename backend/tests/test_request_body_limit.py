import json
import unittest

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

from app.core.request_body_limit import RequestBodyLimitMiddleware
from app.schemas.auth import LoginRequest


def _scope(*, path: str = "/", headers: list[tuple[bytes, bytes]] | None = None) -> dict:
    return {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "headers": headers or [],
        "client": ("127.0.0.1", 1234),
        "server": ("testserver", 80),
    }


class RequestBodyLimitTests(unittest.IsolatedAsyncioTestCase):
    async def test_fastapi_body_parser_preserves_limit_status(self) -> None:
        app = FastAPI()
        app.add_middleware(RequestBodyLimitMiddleware, max_bytes=8)

        @app.post("/body")
        async def accept_body(body: dict) -> dict:
            return body

        async def chunks():
            yield b'{"a":'
            yield b'"b"}'

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            response = await client.post("/body", content=chunks(), headers={"Content-Type": "application/json"})
        self.assertEqual(response.status_code, 413)
        self.assertEqual(response.json(), {"detail": "request_body_too_large"})

    async def _invoke(
        self,
        messages: list[dict],
        *,
        max_bytes: int = 4,
        path: str = "/",
        headers: list[tuple[bytes, bytes]] | None = None,
        route_limits: dict[tuple[str, str], int] | None = None,
    ) -> tuple[list[dict], list[bytes]]:
        pending = list(messages)
        sent: list[dict] = []
        consumed: list[bytes] = []

        async def receive() -> dict:
            return pending.pop(0)

        async def send(message: dict) -> None:
            sent.append(message)

        async def app(scope: dict, receive, send) -> None:
            body = bytearray()
            while True:
                message = await receive()
                chunk = message.get("body", b"")
                consumed.append(chunk)
                body.extend(chunk)
                if not message.get("more_body", False):
                    break
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": bytes(body)})

        middleware = RequestBodyLimitMiddleware(
            app,
            max_bytes=max_bytes,
            route_limits=route_limits,
        )
        await middleware(_scope(path=path, headers=headers), receive, send)
        return sent, consumed

    async def test_declared_oversize_is_rejected_without_calling_app(self) -> None:
        sent, consumed = await self._invoke(
            [{"type": "http.request", "body": b"abcde"}],
            headers=[(b"content-length", b"5")],
        )

        self.assertEqual(sent[0]["status"], 413)
        self.assertEqual(consumed, [])

    async def test_chunked_oversize_is_rejected_during_stream(self) -> None:
        sent, consumed = await self._invoke(
            [
                {"type": "http.request", "body": b"abc", "more_body": True},
                {"type": "http.request", "body": b"de", "more_body": False},
            ]
        )

        self.assertEqual(sent[0]["status"], 413)
        self.assertEqual(consumed, [b"abc"])

    async def test_body_at_limit_reaches_app_unchanged(self) -> None:
        sent, consumed = await self._invoke(
            [
                {"type": "http.request", "body": b"ab", "more_body": True},
                {"type": "http.request", "body": b"cd", "more_body": False},
            ]
        )

        self.assertEqual(sent[0]["status"], 200)
        self.assertEqual(sent[1]["body"], b"abcd")
        self.assertEqual(consumed, [b"ab", b"cd"])

    async def test_login_route_uses_smaller_limit(self) -> None:
        oversized = [{"type": "http.request", "body": b"abcde", "more_body": False}]
        allowed = [{"type": "http.request", "body": b"abcd", "more_body": False}]
        route_limits = {("POST", "/api/auth/login"): 4}

        login_sent, _ = await self._invoke(
            oversized,
            max_bytes=10,
            path="/api/auth/login",
            route_limits=route_limits,
        )
        allowed_login_sent, _ = await self._invoke(
            allowed,
            max_bytes=10,
            path="/api/auth/login",
            route_limits=route_limits,
        )
        other_sent, _ = await self._invoke(
            oversized,
            max_bytes=10,
            path="/api/other",
            route_limits=route_limits,
        )

        self.assertEqual(login_sent[0]["status"], 413)
        self.assertEqual(allowed_login_sent[0]["status"], 200)
        self.assertEqual(other_sent[0]["status"], 200)

    async def test_maximum_valid_login_payload_reaches_app(self) -> None:
        body = json.dumps(
            {"email": "person@example.com", "password": "x" * 128}
        ).encode()

        sent, consumed = await self._invoke(
            [{"type": "http.request", "body": body, "more_body": False}],
            max_bytes=32 * 1024 * 1024,
            path="/api/auth/login",
            route_limits={("POST", "/api/auth/login"): 8 * 1024},
        )

        self.assertEqual(sent[0]["status"], 200)
        self.assertEqual(sent[1]["body"], body)
        self.assertEqual(consumed, [body])


class LoginRequestTests(unittest.TestCase):
    def test_password_limit_matches_account_management_contract(self) -> None:
        valid = LoginRequest(email="person@example.com", password="x" * 128)

        self.assertEqual(len(valid.password), 128)
        with self.assertRaises(ValidationError):
            LoginRequest(email="person@example.com", password="x" * 129)


if __name__ == "__main__":
    unittest.main()
