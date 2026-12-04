"""restmcp resources derived from MCP tools.

The dataclasses mirror the restmcp ones field for field and default for default,
minus the fields no spec sets, so ``py_constructor`` renders each into its restmcp
constructor with only the fields the spec sets.
"""

from dataclasses import dataclass

from yaml_api_generator.ir import IRBulkRoute, IRMcpTool, IRRoute


@dataclass(frozen=True)
class Paging:
    strategy: str
    default: int
    max: int


@dataclass(frozen=True)
class BulkOp:
    op: str
    path: str
    fields: tuple[str, ...] = ()
    max: int = 200


@dataclass(frozen=True)
class Resource:
    name: str
    description: str
    path: str | None = None
    item_path: str | None = None
    fallback_paths: tuple[str, ...] = ()
    paging: Paging | None = None
    omit: frozenset[str] = frozenset()
    writes: tuple[BulkOp, ...] = ()


@dataclass(frozen=True)
class McpResourceBuilder:
    """Builds the resource of each tool with paths relative to ``prefix``, which the
    server's API base URL ends with, and bulk writes only under the ``writes`` ceiling."""

    prefix: str
    writes: bool

    def build(self, tool: IRMcpTool) -> Resource:
        return Resource(
            name=tool.name,
            description=tool.description,
            path=self._path(tool.list_route),
            item_path=self._path(tool.get_route),
            fallback_paths=tuple(map(self._path, tool.fallbacks)),
            paging=_paging(tool.list_route),
            omit=tool.omit,
            writes=tuple(map(self._bulk_op, tool.bulk)) if self.writes else (),
        )

    def _path(self, route: IRRoute | IRBulkRoute | None) -> str | None:
        return route and route.path.removeprefix(self.prefix)

    def _bulk_op(self, route: IRBulkRoute) -> BulkOp:
        return BulkOp(op=route.operation, path=self._path(route), fields=route.fields, max=route.max)


def _paging(route: IRRoute | None) -> Paging | None:
    pagination = route and route.pagination
    return pagination and Paging(
        strategy=pagination.strategy, default=pagination.size.default, max=pagination.size.max
    )
