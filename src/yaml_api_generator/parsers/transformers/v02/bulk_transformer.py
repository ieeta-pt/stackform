"""Bulk routes: a controller's create, update or delete route run once per item of one request.

``bulk.<op>`` names the controller route of the same name, which must be a
repository CRUD ``<op>`` without a handler. The bulk route answers
``POST <collection path>/bulk/<op>`` and always inherits the source's access.
"""

from collections.abc import Iterator
from typing import Any

from yaml_api_generator.ir import DEFAULT_BULK_MAX, IRBulkRoute, IRCollection, IRRoute
from yaml_api_generator.parsers.errors import ConfigError

Endpoints = dict[tuple[str, str], IRRoute]


class BulkTransformer:
    def derive(
        self,
        controllers: dict[str, Any],
        routes: list[IRRoute],
        collections: dict[str, IRCollection],
        prefix: str,
    ) -> tuple[tuple[IRBulkRoute, ...], list[ConfigError]]:
        endpoints = {(route.method.upper(), route.path): route for route in routes}
        bulk_routes: list[IRBulkRoute] = []
        errors: list[ConfigError] = []
        for ctrl_name, ctrl in controllers.items():
            if not isinstance(ctrl, dict):
                continue
            for op, cfg in (ctrl.get("bulk") or {}).items():
                entry = _BulkEntry(f"controllers.{ctrl_name}.bulk.{op}", op, cfg or {})
                source = entry.source(ctrl, prefix, endpoints)
                entry_errors = list(entry.errors(source, collections, endpoints))
                errors.extend(entry_errors)
                if not entry_errors:
                    bulk_routes.append(entry.route(source))
        return tuple(bulk_routes), errors


class _BulkEntry:
    def __init__(self, location: str, op: str, cfg: dict[str, Any]) -> None:
        self.location = location
        self.op = op
        self.cfg = cfg

    def source(self, ctrl: dict[str, Any], prefix: str, endpoints: Endpoints) -> IRRoute | None:
        declared = (ctrl.get("routes") or {}).get(self.op)
        if not isinstance(declared, dict):
            return None
        path = prefix + ctrl.get("base_path", "") + declared["path"]
        return endpoints.get((declared["method"].upper(), path))

    def route(self, source: IRRoute) -> IRBulkRoute:
        return IRBulkRoute(
            path=_bulk_path(source, self.op),
            fields=tuple(self.cfg.get("fields") or ()),
            max=self.cfg.get("max", DEFAULT_BULK_MAX),
            source=source,
        )

    def errors(
        self, source: IRRoute | None, collections: dict[str, IRCollection], endpoints: Endpoints
    ) -> Iterator[ConfigError]:
        if source is None:
            yield self._error(
                "BULK_ROUTE_MISSING",
                f"the controller declares no '{self.op}' route to run in bulk",
                f"Declare a '{self.op}' route on this controller",
            )
            return
        collection = collections.get(source.collection)
        if not _supports(source, self.op, collection):
            yield self._error(
                "BULK_OPERATION_UNSUPPORTED",
                f"route '{self.op}' is not a repository {self.op} of a record without file fields",
                "Bulk runs repository create, update and delete routes without handlers",
            )
            return
        fields = self.cfg.get("fields") or ()
        if fields and self.op != "update":
            yield self._error(
                "BULK_FIELDS_UNSUPPORTED",
                f"'fields' restricts an update patch, but this is a bulk {self.op}",
                "Remove 'fields'",
            )
        yield from (
            self._error(
                "BULK_FIELD_UNKNOWN",
                f"entity '{collection.entity_name}' has no field '{name}'",
                "List fields of the source route's entity",
            )
            for name in fields
            if name not in collection.fields
        )
        path = _bulk_path(source, self.op)
        if ("POST", path) in endpoints:
            yield self._error(
                "BULK_PATH_COLLISION",
                f"bulk route POST {path} collides with a declared route",
                "Rename the declared route",
            )

    def _error(self, code: str, reason: str, hint: str) -> ConfigError:
        return ConfigError(code=code, message=f"Bulk '{self.op}': {reason}", path=self.location, hint=hint)


def _record_suffix(route: IRRoute) -> str:
    return f"/{{{route.record_param}}}" if route.record_param else ""


def _supports(route: IRRoute, op: str, collection: IRCollection | None) -> bool:
    return (
        route.serves_crud
        and route.operation == op
        and collection is not None
        and not collection.files
        and (op == "create" or (bool(route.record_param) and route.path.endswith(_record_suffix(route))))
    )


def _bulk_path(source: IRRoute, op: str) -> str:
    return f"{source.path.removesuffix(_record_suffix(source))}/bulk/{op}"
