"""Completes the SDK's ``WWW-Authenticate`` challenge with the scope clients must request."""

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send


class ScopeChallengeMiddleware:
    """Appends ``scope`` to every bearer challenge lacking it (RFC 6750 section 3).

    The MCP authorization spec has clients request the challenge's scope first, and the
    SDK's challenge carries only ``resource_metadata``.
    """

    def __init__(self, app: ASGIApp, required_scope: str) -> None:
        self.app = app
        self.required_scope = required_scope

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        async def challenged(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                challenge = headers.get("www-authenticate")
                if challenge and "scope=" not in challenge:
                    headers["www-authenticate"] = f'{challenge}, scope="{self.required_scope}"'
            await send(message)

        await self.app(scope, receive, challenged)
