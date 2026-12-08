"""MCP tools derived from the routes of a spec, one per route."""

from pathlib import Path

import pytest

from yaml_api_generator.generators.backend.context_builder import build_context
from yaml_api_generator.generators.mcp.tools import derive_tools
from yaml_api_generator.parsers.yaml_parser import load_and_generate_ir
from yaml_api_generator.runtime.mcp_bridge import Operation, Tool
from yaml_api_generator.server.common.context_builder import build_runtime_context
from yaml_api_generator.server.fastapi.factory import route_body_model
from tests.conftest import VALID_DIR

V03_EXAMPLES = Path(__file__).parents[2] / "examples" / "v03"


def _tools(spec: Path) -> dict[str, Tool]:
    document = load_and_generate_ir(str(spec)).ir
    return {tool.name: tool for tool in derive_tools(build_context(document), build_runtime_context(document))}


@pytest.fixture(scope="module")
def full_grammar() -> dict[str, Tool]:
    return _tools(VALID_DIR / "v03-full-grammar.yaml")


def test_one_tool_per_route_named_after_collection_and_operation(full_grammar):
    assert list(full_grammar) == [
        "users_list", "users_create", "posts_list", "posts_create", "posts_list_drafts", "posts_create_drafts",
        "users_get", "users_update", "users_replace", "users_delete", "posts_get", "posts_delete", "posts_update",
        "posts_publish",
    ]


def test_tool_calls_the_route_it_was_derived_from(full_grammar):
    assert full_grammar["posts_update"].operation == Operation("PUT", "/api/posts/{slug}/edit", ("slug",))


def test_body_schema_is_the_development_server_body_model():
    document = load_and_generate_ir(str(VALID_DIR / "v03-full-grammar.yaml")).ir
    runtime = build_runtime_context(document)
    draft_route = next(route for route in runtime.routes if (route.method, route.path) == ("POST", "/api/drafts"))
    tools = {tool.name: tool for tool in derive_tools(build_context(document), runtime)}

    body = tools["posts_create_drafts"].input_schema["properties"]["body"]

    assert body == route_body_model(runtime, draft_route).model_json_schema()
    assert body["title"] == "Draft"


@pytest.mark.parametrize(
    ("name", "properties", "required"),
    [
        ("posts_list", {"query"}, []),
        ("users_get", {"id", "query"}, ["id"]),
        ("users_update", {"id", "body"}, ["id", "body"]),
        ("users_delete", {"id"}, ["id"]),
        ("posts_publish", {"slug", "body"}, ["slug"]),
    ],
)
def test_input_schema_holds_path_parameters_query_and_body(full_grammar, name, properties, required):
    schema = full_grammar[name].input_schema

    assert set(schema["properties"]) == properties
    assert schema["required"] == required
    assert schema["additionalProperties"] is False


def test_login_route_derives_no_tool():
    tools = _tools(V03_EXAMPLES / "password-role" / "spec.yaml")

    assert list(tools) == ["users_list", "users_create", "users_get"]
    assert all(not tool.operation.path.endswith("/login") for tool in tools.values())


def test_file_routes_derive_no_tool():
    tools = _tools(V03_EXAMPLES / "files" / "spec.yaml")

    assert {tool.operation.path for tool in tools.values()} == {
        "/api/documents", "/api/documents/{id}", "/api/assets", "/api/assets/{id}",
    }
