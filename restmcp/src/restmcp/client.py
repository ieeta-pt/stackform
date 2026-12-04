"""Async JSON client for the upstream API, authorized per request by an injected callable."""

import logging
from collections.abc import Awaitable, Callable, Mapping
from types import TracebackType
from typing import Any, Self

import httpx

from restmcp.errors import RestrictedError, UpstreamError

logger = logging.getLogger(__name__)

Authorization = Callable[[], Awaitable[str]]
"""Produces the ``Authorization`` header value for the request being sent."""


class RestClient:
    """JSON client bound to one upstream base URL.

    The upstream API is the sole authority on authorization: the client sends whatever
    ``authorization`` yields and turns a 403 into ``RestrictedError``.
    """

    def __init__(
        self,
        base_url: str,
        authorization: Authorization,
        timeout: float = 30.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.authorization = authorization
        self._http = httpx.AsyncClient(
            base_url=base_url.rstrip("/") + "/", timeout=timeout, transport=transport
        )

    async def get(self, path: str, params: Mapping[str, str | int] | None = None) -> Any:
        """Fetch ``path`` and return the decoded JSON body; see ``_send`` for errors.

        ``params`` join any query ``path`` already carries.
        """
        return await self._send("GET", path, params=httpx.URL(path).params.merge(params))

    async def post(self, path: str, json: Mapping[str, Any]) -> Any:
        """Post ``json`` to ``path`` and return the decoded JSON body; see ``_send`` for errors."""
        return await self._send("POST", path, json=json)

    async def _send(self, method: str, path: str, **options: Any) -> Any:
        """Issue one authorized request and decode the JSON answer.

        Raises:
            RestrictedError: The upstream answered 403.
            UpstreamError: Any other non-2xx status, or a transport failure.
        """
        headers = {"Authorization": await self.authorization()}
        try:
            response = await self._http.request(method, path.lstrip("/"), headers=headers, **options)
        except httpx.HTTPError as exc:
            logger.error("Upstream unreachable for %s: %s", path, exc)
            raise UpstreamError(f"Upstream request failed: {exc}") from exc
        logger.debug("%s %s -> %s", method, path, response.status_code)
        if response.status_code == httpx.codes.FORBIDDEN:
            raise RestrictedError(path)
        if response.is_error:
            raise UpstreamError(
                f"Upstream returned {response.status_code} for {path}: {response.text[:500]}",
                response.status_code,
            )
        return response.json()

    async def aclose(self) -> None:
        """Release the underlying connection pool."""
        await self._http.aclose()

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self.aclose()
