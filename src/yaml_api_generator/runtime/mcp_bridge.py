"""MCP tools as calls to the generated REST API, made with the credentials of the MCP caller."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

import httpx


@dataclass(frozen=True)
class Operation:
    """The REST route a tool calls; its path parameters are filled from the tool arguments."""

    method: str
    path: str
    path_params: tuple[str, ...] = ()

    def url(self, arguments: Mapping[str, Any]) -> str:
        return self.path.format_map({name: quote(str(arguments[name]), safe="") for name in self.path_params})


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    input_schema: dict[str, Any]
    operation: Operation


class ApiBridge:
    """Sends each tool call to the REST API, forwarding the caller's ``Authorization`` header unchanged."""

    def __init__(self, client: httpx.AsyncClient):
        self._client = client

    async def call(self, tool: Tool, arguments: Mapping[str, Any], authorization: str | None) -> httpx.Response:
        return await self._client.request(
            tool.operation.method,
            tool.operation.url(arguments),
            params=arguments.get("query"),
            json=arguments.get("body"),
            headers={"Authorization": authorization} if authorization else None,
        )
