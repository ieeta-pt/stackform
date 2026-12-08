"""MCP tools derived from the routes of the generated REST API, one tool per route.

A tool is named ``<collection>_<operation>``. Routes sharing that name are told
apart by the literal segments of their paths, so ``POST /users`` stays
``users_create`` while ``POST /users/register`` becomes ``users_create_register``.
Login routes are left out: they hand out credentials instead of acting on
records, and the MCP caller already holds its own. Refresh and file routes are
not part of ``CompileContext.routes``, so they never reach a tool either.
"""

from collections import Counter
from typing import Any

from pydantic import BaseModel

from yaml_api_generator.generators.backend.compile_context import CompileContext, RouteDescriptor
from yaml_api_generator.runtime.mcp_bridge import Operation, Tool
from yaml_api_generator.server.common.server_context import RuntimeContext
from yaml_api_generator.server.fastapi.factory import route_body_model
from yaml_api_generator.utils.strings import to_py_identifier

LOGIN_OPERATION = "login"
BODY_METHODS = frozenset({"POST", "PUT", "PATCH"})
QUERY_SCHEMA = {
    "type": "object",
    "description": "Query string parameters, such as filters and pagination",
    "additionalProperties": {"type": "string"},
}


def derive_tools(context: CompileContext, runtime: RuntimeContext) -> list[Tool]:
    """Each tool's body schema is the one of the model the development server validates that route's body with."""
    runtime_routes = {(route.method, route.path): route for route in runtime.routes}
    routes = [route for route in context.routes if route.operation != LOGIN_OPERATION]
    tools = [
        Tool(
            name=name,
            description=f"{route.method} {route.path}: the {route.operation} operation on {_resource(route)}",
            input_schema=_input_schema(route, route_body_model(runtime, runtime_routes[route.method, route.path])),
            operation=Operation(route.method, route.path, tuple(route.path_params)),
        )
        for route, name in zip(routes, _tool_names(routes))
    ]
    if duplicates := sorted(name for name, count in Counter(tool.name for tool in tools).items() if count > 1):
        raise ValueError(f"Routes derive clashing MCP tool names: {', '.join(duplicates)}")
    return tools


def _literal_segments(route: RouteDescriptor) -> list[str]:
    return [segment for segment in route.relative_path.split("/") if segment and not segment.startswith("{")]


def _resource(route: RouteDescriptor) -> str:
    return route.collection or _literal_segments(route)[0]


def _tool_names(routes: list[RouteDescriptor]) -> list[str]:
    names = [f"{_resource(route)}_{route.operation}" for route in routes]
    shared = {name for name, count in Counter(names).items() if count > 1}
    return [
        to_py_identifier(
            "_".join([name, *(s for s in _literal_segments(route) if s != _resource(route))])
            if name in shared
            else name
        )
        for route, name in zip(routes, names)
    ]


def _input_schema(route: RouteDescriptor, body_model: type[BaseModel] | None) -> dict[str, Any]:
    body = body_model.model_json_schema() if body_model else {"type": "object"} if route.method in BODY_METHODS else None
    return {
        "type": "object",
        "properties": {
            **{name: {"type": "string"} for name in route.path_params},
            **({"query": QUERY_SCHEMA} if route.method == "GET" else {}),
            **({"body": body} if body is not None else {}),
        },
        "required": [*route.path_params, *(["body"] if body_model else [])],
        "additionalProperties": False,
    }
