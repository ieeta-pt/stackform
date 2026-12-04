"""RFC 8693 token exchange: the caller's MCP token becomes a token aimed at the upstream API."""

import time
from dataclasses import dataclass
from hashlib import sha256

import httpx
from cachetools import TLRUCache
from mcp.server.auth.provider import AccessToken
from pydantic import SecretStr

from restmcp.errors import ExchangeError

TOKEN_EXCHANGE_GRANT = "urn:ietf:params:oauth:grant-type:token-exchange"
ACCESS_TOKEN_TYPE = "urn:ietf:params:oauth:token-type:access_token"


@dataclass(frozen=True, slots=True)
class Grant:
    """An exchanged token and the epoch second after which it is no longer served from cache."""

    token: str
    expires_at: float


class TokenExchanger:
    """Exchanges verified MCP tokens as a confidential client, caching each result.

    The cache is keyed by the sha256 of the subject token, so raw caller tokens are never
    held, and an entry lives until ``leeway`` seconds before either token expires.
    """

    def __init__(
        self,
        token_url: str,
        client_id: str,
        client_secret: SecretStr,
        audience: str,
        timeout: float = 30.0,
        transport: httpx.AsyncBaseTransport | None = None,
        leeway: float = 30.0,
        maxsize: int = 10_000,
    ) -> None:
        self._token_url = token_url
        self._credentials = httpx.BasicAuth(client_id, client_secret.get_secret_value())
        self._audience = audience
        self._leeway = leeway
        self._http = httpx.AsyncClient(timeout=timeout, transport=transport)
        self._grants: TLRUCache[str, Grant] = TLRUCache(
            maxsize, ttu=lambda _key, grant, _now: grant.expires_at, timer=time.time
        )

    async def exchange(self, subject: AccessToken) -> str:
        """Return an upstream token carrying ``subject``'s identity.

        Raises:
            ExchangeError: The token endpoint was unreachable or refused the exchange.
        """
        digest = sha256(subject.token.encode()).hexdigest()
        grant = self._grants.get(digest)
        if grant is None:
            grant = await self._request(subject)
            self._grants[digest] = grant
        return grant.token

    async def _request(self, subject: AccessToken) -> Grant:
        form = {
            "grant_type": TOKEN_EXCHANGE_GRANT,
            "subject_token": subject.token,
            "subject_token_type": ACCESS_TOKEN_TYPE,
            "requested_token_type": ACCESS_TOKEN_TYPE,
            "audience": self._audience,
        }
        try:
            response = await self._http.post(self._token_url, data=form, auth=self._credentials)
        except httpx.HTTPError as exc:
            raise ExchangeError(f"Token endpoint unreachable: {exc}") from exc
        if response.is_error:
            raise ExchangeError(f"Token exchange refused ({response.status_code}): {response.text[:500]}")
        body = response.json()
        issued = time.time() + body["expires_in"]
        expires_at = min(issued, subject.expires_at or issued) - self._leeway
        return Grant(body["access_token"], expires_at)
