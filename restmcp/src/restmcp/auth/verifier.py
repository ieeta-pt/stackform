"""Validation of the bearer tokens MCP clients send, against the authorization server's JWKS."""

from typing import Any

import anyio.to_thread
import jwt
from jwt import PyJWKClient
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.provider import AccessToken, TokenVerifier

from restmcp.errors import RestMcpError

REQUIRED_CLAIMS = ["exp", "iss", "aud", "sub"]


class JwksTokenVerifier(TokenVerifier):
    """Accepts only signed, unexpired tokens from ``issuer`` whose ``aud`` contains ``resource``.

    Scopes are reported, not enforced: ``AuthSettings.required_scopes`` turns a missing scope
    into the spec's 403 ``insufficient_scope`` challenge rather than a 401.
    """

    def __init__(self, jwks: PyJWKClient, issuer: str, resource: str) -> None:
        self._jwks = jwks
        self._issuer = issuer
        self._resource = resource

    async def verify_token(self, token: str) -> AccessToken | None:
        try:
            key = await anyio.to_thread.run_sync(self._jwks.get_signing_key_from_jwt, token)
            claims: dict[str, Any] = jwt.decode(
                token,
                key,
                algorithms=[key.algorithm_name],
                issuer=self._issuer,
                audience=self._resource,
                options={"require": REQUIRED_CLAIMS},
            )
        except jwt.PyJWTError:
            return None
        return AccessToken(
            token=token,
            client_id=claims.get("azp", ""),
            scopes=claims.get("scope", "").split(),
            expires_at=claims["exp"],
            resource=self._resource,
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
