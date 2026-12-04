"""Validation of the bearer tokens MCP clients send, against the authorization server's JWKS."""

import math
import threading
import time
from typing import Any

import anyio.to_thread
import jwt
from jwt import PyJWK, PyJWKClient
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.provider import AccessToken, TokenVerifier

from restmcp.errors import RestMcpError

REQUIRED_CLAIMS = ["exp", "iss", "aud", "sub"]


class ThrottledJwksClient(PyJWKClient):
    """A JWKS client that refetches the key set for an unknown ``kid`` at most once per ``cooldown``.

    ``PyJWKClient`` refetches on every unknown ``kid``, so unauthenticated tokens with made-up
    ``kid`` headers would otherwise cost one blocking authorization-server request each.
    """

    def __init__(self, uri: str, cooldown: float = 60.0, **options: Any) -> None:
        super().__init__(uri, **options)
        self._cooldown = cooldown
        self._refreshed = -math.inf
        self._lock = threading.Lock()

    def get_signing_keys(self, refresh: bool = False) -> list[PyJWK]:
        return super().get_signing_keys(refresh and self._claim_refresh())

    def _claim_refresh(self) -> bool:
        with self._lock:
            now = time.monotonic()
            if now - self._refreshed < self._cooldown:
                return False
            self._refreshed = now
            return True


class JwksTokenVerifier(TokenVerifier):
    """Accepts only signed, unexpired tokens from ``issuer`` whose ``aud`` contains ``resource``.

    ``aud`` matches ``resource`` with or without a trailing slash, as the SDK's resource check
    does. Scopes are reported, not enforced: ``AuthSettings.required_scopes`` turns a missing
    scope into the spec's 403 ``insufficient_scope`` challenge rather than a 401.
    """

    def __init__(self, jwks: PyJWKClient, issuer: str, resource: str) -> None:
        self._jwks = jwks
        self._issuer = issuer
        canonical = resource.removesuffix("/")
        self._audiences = [canonical, f"{canonical}/"]

    async def verify_token(self, token: str) -> AccessToken | None:
        try:
            key = await anyio.to_thread.run_sync(self._jwks.get_signing_key_from_jwt, token)
            claims: dict[str, Any] = jwt.decode(
                token,
                key,
                algorithms=[key.algorithm_name],
                issuer=self._issuer,
                audience=self._audiences,
                options={"require": REQUIRED_CLAIMS},
            )
        except jwt.PyJWTError:
            return None
        return AccessToken(
            token=token,
            client_id=claims.get("azp", ""),
            scopes=claims.get("scope", "").split(),
            expires_at=claims["exp"],
            subject=claims["sub"],
            claims=claims,
        )


def verified_token() -> AccessToken:
    """The token verified for the MCP request being served.

    Raises:
        RestMcpError: No verified token, which only happens outside an authenticated HTTP request.
    """
    token = get_access_token()
    if token is None:
        raise RestMcpError("The request carries no verified token.")
    return token
