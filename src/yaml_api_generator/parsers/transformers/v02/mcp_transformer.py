"""MCP tools: each readable controller becomes a tool reading through the REST API.

A root ``mcp`` block turns the server on. Every controller with a list or get
route then becomes a tool unless its ``mcp`` hint is ``false``; a hint object
names and describes the tool, strips fields from its records and lists the
controllers whose list route is tried after a 403. Writes are the controller's
bulk routes only.
"""

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from functools import cached_property
from typing import Any

from yaml_api_generator.ir import (
    IRBulkRoute,
    IRCollection,
    IRMcp,
    IRMcpTool,
    IROperation,
    IRRepository,
    IRRoute,
    IRVendoredImport,
)
from yaml_api_generator.parsers.errors import ConfigError
from yaml_api_generator.utils.strings import to_snake_case

# A list is a CRUD list or a query answering with every matching row, whatever record parameter its path implies.
_READ_SHAPES: dict[str, Callable[[IRRoute, IROperation | None], bool]] = {
    "list": lambda route, query: (route.operation == "list" and route.record_param is None) or bool(query and query.lists),
    "get": lambda route, _: (
        route.operation == "get" and route.record_param is not None and route.path_params[-1] == route.record_param
    ),
}


class McpTransformer:
    def derive(
        self,
        config: dict[str, Any] | None,
        controllers: dict[str, Any],
        routes: list[IRRoute],
        bulk_routes: tuple[IRBulkRoute, ...],
        collections: dict[str, IRCollection],
        repositories: dict[str, IRRepository],
        extend: IRVendoredImport | None,
        prefix: str,
    ) -> tuple[IRMcp | None, list[ConfigError]]:
        if config is None:
            return None, []
        declared = {
            name: _Controller(
                name,
                ctrl,
                prefix + ctrl.get("base_path", ""),
                tuple(route for route in routes if route.controller == name),
                repositories,
            )
            for name, ctrl in controllers.items()
            if isinstance(ctrl, dict)
        }
        exposed = [controller for controller in declared.values() if controller.hint is not False]
        tools = tuple(controller.tool(declared, bulk_routes) for controller in exposed if controller.reads)
        errors = [
            *(error for controller in exposed for error in controller.errors(declared, collections)),
            *_collisions(tools),
            *_unknown_extend(config.get("extend"), extend),
        ]
        return IRMcp(**config | {"extend": extend}, tools=tools), errors


@dataclass(frozen=True)
class _Controller:
    name: str
    cfg: dict[str, Any]
    base: str
    routes: tuple[IRRoute, ...]
    repositories: dict[str, IRRepository]

    @property
    def hint(self) -> dict[str, Any] | bool | None:
        return self.cfg.get("mcp")

    @property
    def options(self) -> dict[str, Any]:
        return self.hint if isinstance(self.hint, dict) else {}

    @property
    def location(self) -> str:
        return f"controllers.{self.name}.mcp"

    @cached_property
    def list_route(self) -> IRRoute | None:
        return _single(self._reads("list"))

    @cached_property
    def get_route(self) -> IRRoute | None:
        return _single(self._reads("get"))

    def _reads(self, operation: str) -> tuple[IRRoute, ...]:
        """GET routes serving ``operation``, narrowed to those on the base path when any are."""
        found = tuple(
            route
            for route in self.routes
            if route.method.upper() == "GET" and _READ_SHAPES[operation](route, self._query(route))
        )
        return tuple(route for route in found if route.collection_path == self.base) or found

    def _query(self, route: IRRoute) -> IROperation | None:
        repository = self.repositories.get(route.collection or "")
        return repository.operations.get(route.operation) if repository else None

    @property
    def reads(self) -> bool:
        return bool(self.list_route or self.get_route)

    @property
    def stem(self) -> str:
        return self.options.get("name") or to_snake_case(self.name)

    @property
    def description(self) -> str:
        return self.options.get("description") or f"{self.stem.replace('_', ' ').capitalize()} visible to the caller."

    @property
    def fallback_names(self) -> tuple[str, ...]:
        return tuple(self.options.get("fallback") or ())

    def tool(self, declared: dict[str, "_Controller"], bulk_routes: tuple[IRBulkRoute, ...]) -> IRMcpTool:
        fallbacks = (declared[name].list_route for name in self.fallback_names if name in declared)
        return IRMcpTool(
            controller=self.name,
            name=self.stem,
            description=self.description,
            list_route=self.list_route,
            get_route=self.get_route,
            fallbacks=tuple(route for route in fallbacks if route is not None),
            omit=frozenset(self.options.get("omit") or ()),
            bulk=tuple(route for route in bulk_routes if route.source.controller == self.name),
        )

    def errors(self, declared: dict[str, "_Controller"], collections: dict[str, IRCollection]) -> Iterator[ConfigError]:
        yield from (
            ConfigError(
                code="MCP_AMBIGUOUS_ROUTE",
                message=f"Controller '{self.name}' has {len(reads)} {operation} routes and none alone on its base path",
                path=self.location,
                hint="Set mcp: false on this controller, or move the extra routes to their own controller",
            )
            for operation in _READ_SHAPES
            if len(reads := self._reads(operation)) > 1
        )
        read = self.list_route or self.get_route
        if read is None:
            if isinstance(self.hint, dict) and not any(map(self._reads, _READ_SHAPES)):
                yield ConfigError(
                    code="MCP_NO_READ_ROUTE",
                    message=f"Controller '{self.name}' has no list or get route to expose",
                    path=self.location,
                    hint="Remove the hint, or declare a GET list or get route",
                )
            return
        yield from self._route_mismatch(collections)
        fields = collection.fields if (collection := _collection(read, collections)) else {}
        yield from (
            ConfigError(
                code="MCP_OMIT_UNKNOWN_FIELD",
                message=f"Entity of controller '{self.name}' has no field '{field}'",
                path=f"{self.location}.omit",
                hint="List fields of the controller's entity",
            )
            for field in self.options.get("omit") or ()
            if field not in fields
        )
        yield from self._fallback_errors(declared, collections)

    def _route_mismatch(self, collections: dict[str, IRCollection]) -> Iterator[ConfigError]:
        """The list and get routes must serve one entity, the one ``omit`` is checked against."""
        if self.list_route is None or self.get_route is None:
            return
        listed, got = (_entity(route, collections) for route in (self.list_route, self.get_route))
        if listed != got:
            yield ConfigError(
                code="MCP_ROUTE_MISMATCH",
                message=f"Controller '{self.name}' lists '{listed}' records but gets '{got}' records",
                path=self.location,
                hint="Point the list and get routes at the same entity, or split them into two controllers",
            )

    def _fallback_errors(
        self, declared: dict[str, "_Controller"], collections: dict[str, IRCollection]
    ) -> Iterator[ConfigError]:
        location = f"{self.location}.fallback"
        for name in self.fallback_names:
            target = declared.get(name)
            if target is None:
                yield ConfigError(
                    code="MCP_FALLBACK_UNKNOWN",
                    message=f"Fallback '{name}' names no controller",
                    path=location,
                    hint="Name a declared controller",
                )
            elif target.list_route is None:
                yield ConfigError(
                    code="MCP_FALLBACK_NO_LIST_ROUTE",
                    message=f"Fallback '{name}' has {len(target._reads('list'))} list routes and needs exactly one",
                    path=location,
                    hint="Give the fallback controller one GET list route, or one on its base path",
                )
            elif not _interchangeable(self.list_route, target.list_route, collections):
                yield ConfigError(
                    code="MCP_FALLBACK_MISMATCH",
                    message=(
                        f"Fallback '{name}' does not list the records of '{self.name}' "
                        "under the same path placeholders and pagination"
                    ),
                    path=location,
                    hint="Fall back only to a list route of the same entity taking the same placeholders and pagination",
                )
        if self.name in _reachable(self.name, declared):
            yield ConfigError(
                code="MCP_FALLBACK_CYCLE",
                message=f"Controller '{self.name}' falls back to itself",
                path=location,
                hint="Remove a fallback from the cycle",
            )


def _single(routes: tuple[IRRoute, ...]) -> IRRoute | None:
    return routes[0] if len(routes) == 1 else None


def _collection(route: IRRoute, collections: dict[str, IRCollection]) -> IRCollection | None:
    return collections.get(route.collection) if route.collection else None


def _entity(route: IRRoute, collections: dict[str, IRCollection]) -> str | None:
    return collection.entity_name if (collection := _collection(route, collections)) else None


def _interchangeable(route: IRRoute | None, fallback: IRRoute, collections: dict[str, IRCollection]) -> bool:
    return (
        route is not None
        and _entity(route, collections) == _entity(fallback, collections)
        and set(route.path_params) == set(fallback.path_params)
        and route.pagination == fallback.pagination
    )


def _reachable(start: str, declared: dict[str, _Controller]) -> set[str]:
    """Controllers reached from ``start`` by following fallbacks."""
    seen: set[str] = set()
    pending = list(declared[start].fallback_names)
    while pending:
        name = pending.pop()
        if name in declared and name not in seen:
            seen.add(name)
            pending.extend(declared[name].fallback_names)
    return seen


def _collisions(tools: tuple[IRMcpTool, ...]) -> Iterator[ConfigError]:
    owners: dict[str, str] = {}
    for tool in tools:
        if (owner := owners.setdefault(tool.name, tool.controller)) != tool.controller:
            yield ConfigError(
                code="MCP_TOOL_COLLISION",
                message=f"Controllers '{owner}' and '{tool.controller}' both name their tools '{tool.name}'",
                path=f"controllers.{tool.controller}.mcp",
                hint="Give one of them a distinct mcp.name",
            )


def _unknown_extend(alias: str | None, extend: IRVendoredImport | None) -> Iterator[ConfigError]:
    if alias is not None and extend is None:
        yield ConfigError(
            code="MCP_EXTEND_UNKNOWN_IMPORT",
            message=f"mcp.extend names '{alias}', which is no imports alias",
            path="mcp.extend",
            hint="Declare the package under imports, or remove extend",
        )
