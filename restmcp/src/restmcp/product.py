"""What one product server exposes: its resources and any hand-written tools."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from restmcp.resource import Choice, Resource


@dataclass(frozen=True, slots=True)
class Tool:
    """A tool that no resource describes, such as a custom endpoint.

    Parameters of ``fn`` annotated ``RestClient`` receive the server's upstream client and are
    hidden from the tool schema; every other parameter is a tool argument. ``choices`` are
    checked before ``fn`` runs, exactly as a resource's are. An upstream 403 answers the
    restricted result, so ``fn`` should return a JSON object such as ``dict[str, Any]``.
    """

    name: str
    description: str
    fn: Callable[..., Awaitable[Any]]
    read_only: bool = True
    choices: tuple[Choice, ...] = ()


@dataclass(frozen=True, slots=True)
class Product:
    """A product MCP server: ``instructions`` are shown to the model on connect."""

    name: str
    instructions: str
    resources: tuple[Resource, ...]
    tools: tuple[Tool, ...] = ()
