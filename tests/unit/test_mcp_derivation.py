"""MCP tools derived from a spec's readable controllers, and the specs that cannot derive them."""

import pytest
import yaml

from tests.conftest import VALID_DIR
from yaml_api_generator.parsers.yaml_parser import ConfigErrors, generate_ir

SPEC = VALID_DIR / "mcp.yaml"


def _ir(mutate=lambda spec: None):
    spec = yaml.safe_load(SPEC.read_text())
    mutate(spec)
    return generate_ir(spec, VALID_DIR).ir


def _errors(mutate):
    with pytest.raises(ConfigErrors) as raised:
        _ir(mutate)
    return [(error.code, error.path) for error in raised.value.errors]


def _controllers(spec):
    return spec["controllers"]


def _hint(spec, controller):
    return _controllers(spec)[controller].setdefault("mcp", {})


def _summary(tool):
    return (
        tool.name,
        tool.list_route and tool.list_route.path,
        tool.get_route and tool.get_route.path,
        tuple(route.path for route in tool.fallbacks),
        tool.omit,
        tuple((route.operation, route.path, route.fields, route.max) for route in tool.bulk),
    )


def test_server_settings_come_from_the_root_block():
    mcp = _ir().mcp

    assert (mcp.name, mcp.resource, mcp.scope, mcp.client, mcp.audience, mcp.port, mcp.writes, mcp.extend.alias) == (
        "register",
        "https://register.example.com/mcp",
        "mcp:register",
        "register-mcp",
        "register",
        8001,
        True,
        "extras",
    )


def test_readable_controllers_become_tools_in_declaration_order():
    assert [_summary(tool) for tool in _ir().mcp.tools] == [
        (
            "risks",
            "/api/v1/risks",
            "/api/v1/risks/{id}",
            ("/api/v1/me/risks",),
            frozenset(),
            (
                ("update", "/api/v1/risks/bulk/update", ("title",), 50),
                ("delete", "/api/v1/risks/bulk/delete", (), 200),
            ),
        ),
        (
            "assessments",
            "/api/v1/risks/{riskId}/assessments",
            "/api/v1/risks/{riskId}/assessments/{id}",
            (),
            frozenset({"notes", "score"}),
            (),
        ),
    ]


def test_tools_keep_the_spec_placeholders_and_paging():
    risks, assessments = _ir().mcp.tools

    assert assessments.list_route.path_params == ["riskId"]
    assert (assessments.get_route.path_params, assessments.get_route.record_param) == (["riskId", "id"], "id")
    assert assessments.list_route.pagination is None
    assert (risks.list_route.pagination.strategy, risks.list_route.pagination.size.max) == ("offset", 100)
    assert [key.field for key in risks.list_route.pagination.sort] == ["title", "id"]


QUERIES_BY_RISK = {
    "find": {"filter": {"riskId": "$riskId"}},
    "aggregate": {"pipeline": [{"$match": {"riskId": "$riskId"}}]},
}


@pytest.mark.parametrize("command", QUERIES_BY_RISK)
def test_query_answering_every_matching_row_serves_the_list_tool(command):
    def list_through_a_query(spec):
        spec["repositories"]["assessments"]["operations"] = {
            "listForRisk": {"query": {"command": command, **QUERIES_BY_RISK[command]}}
        }
        spec["services"]["riskAssessments"] = {
            "repository": "assessments",
            "operation": "listForRisk",
            "input": {"riskId": "string"},
            "with": {"riskId": "$riskId"},
        }
        _controllers(spec)["riskAssessments"]["routes"]["list"]["service"] = "riskAssessments"

    _, assessments = _ir(list_through_a_query).mcp.tools

    assert (assessments.list_route.operation, assessments.list_route.path) == (
        "listForRisk",
        "/api/v1/risks/{riskId}/assessments",
    )


def test_query_answering_one_row_serves_no_list_tool():
    def get_through_a_query(spec):
        spec["repositories"]["assessments"]["operations"] = {"latest": {"query": {"command": "findOne", "filter": {}}}}
        spec["services"]["latestAssessment"] = {"repository": "assessments", "operation": "latest"}
        _controllers(spec)["riskAssessments"]["routes"]["list"]["service"] = "latestAssessment"

    _, assessments = _ir(get_through_a_query).mcp.tools

    assert assessments.list_route is None


def test_keyset_paging_reaches_the_tool():
    *_, audit_logs = _ir(lambda spec: _controllers(spec)["auditLogs"].pop("mcp")).mcp.tools

    assert (audit_logs.list_route.pagination.strategy, audit_logs.list_route.pagination.size.max) == ("keyset", 50)


def test_description_defaults_to_the_stem():
    _, assessments = _ir().mcp.tools

    assert assessments.description == "Assessments visible to the caller."


def test_unhinted_controller_is_exposed_under_its_snake_case_name():
    tools = _ir(lambda spec: _controllers(spec)["auditLogs"].pop("mcp")).mcp.tools

    assert [(tool.controller, tool.name, tool.description) for tool in tools][-1] == (
        "auditLogs",
        "audit_logs",
        "Audit logs visible to the caller.",
    )


def test_route_carries_its_controller():
    ir = _ir()

    assert {route.controller for route in ir.routes if route.path == "/api/v1/me/risks"} == {"myRisks"}


def test_extend_package_ships_with_the_mcp_server_only():
    ir = _ir(lambda spec: spec["imports"]["extras"].update(requires=["cachetools>=5.5"]))

    assert (ir.mcp.extend.package, ir.vendored_imports, ir.vendored_requirements) == ("mcp_ext", (), ())


def test_handler_cannot_use_the_extend_package():
    def handle_with_extras(spec):
        spec["services"]["risks"]["handler"] = "extras.handle"

    assert _errors(handle_with_extras) == [("IMPORT_UNDECLARED_PACKAGE", "services.risks.handler")]


def test_extend_requirements_are_validated():
    assert _errors(lambda spec: spec["imports"]["extras"].update(requires=["not a requirement"])) == [
        ("IMPORT_REQUIRES_INVALID", "imports")
    ]


def test_spec_without_the_block_has_no_server():
    assert _ir(lambda spec: spec.pop("mcp")).mcp is None


@pytest.mark.parametrize(
    "mutate, expected",
    [
        (
            lambda spec: _hint(spec, "riskAssessments").update(omit=["rating"]),
            [("MCP_OMIT_UNKNOWN_FIELD", "controllers.riskAssessments.mcp.omit")],
        ),
        (
            lambda spec: _hint(spec, "risks").update(fallback=["ghosts"]),
            [("MCP_FALLBACK_UNKNOWN", "controllers.risks.mcp.fallback")],
        ),
        (
            lambda spec: _controllers(spec)["myRisks"].update(
                routes={
                    path: {"service": "list-risks", "method": "GET", "path": path, "access": "public"}
                    for path in ("/x", "/y")
                }
            ),
            [("MCP_FALLBACK_NO_LIST_ROUTE", "controllers.risks.mcp.fallback")],
        ),
        (
            lambda spec: _hint(spec, "risks").update(fallback=["riskAssessments"]),
            [("MCP_FALLBACK_MISMATCH", "controllers.risks.mcp.fallback")],
        ),
        (
            lambda spec: _controllers(spec)["myRisks"]["routes"]["list"].pop("pagination"),
            [("MCP_FALLBACK_MISMATCH", "controllers.risks.mcp.fallback")],
        ),
        (
            lambda spec: _controllers(spec)["myRisks"].update(mcp={"fallback": ["risks"]}),
            [
                ("MCP_FALLBACK_CYCLE", "controllers.risks.mcp.fallback"),
                ("MCP_FALLBACK_CYCLE", "controllers.myRisks.mcp.fallback"),
            ],
        ),
        (
            lambda spec: _hint(spec, "riskAssessments").update(name="risks"),
            [("MCP_TOOL_COLLISION", "controllers.riskAssessments.mcp")],
        ),
        (
            lambda spec: _controllers(spec)["riskAssessments"]["routes"].update(
                open={"service": "list-assessments", "method": "GET", "path": "/{riskId}/open", "access": "public"}
            ),
            [("MCP_AMBIGUOUS_ROUTE", "controllers.riskAssessments.mcp")],
        ),
        (
            lambda spec: _controllers(spec)["riskAssessments"].update(
                routes={
                    path: {"service": "list-assessments", "method": "GET", "path": path, "access": "public"}
                    for path in ("/{riskId}/assessments", "/{riskId}/open")
                }
            ),
            [("MCP_AMBIGUOUS_ROUTE", "controllers.riskAssessments.mcp")],
        ),
        (
            lambda spec: _controllers(spec)["risks"]["routes"]["get"].update(service="get-assessments"),
            [("MCP_ROUTE_MISMATCH", "controllers.risks.mcp")],
        ),
        (
            lambda spec: _controllers(spec).update(
                reports={
                    "base_path": "/reports",
                    "mcp": {},
                    "routes": {"create": {"service": "risks", "method": "POST", "path": "", "access": "public"}},
                }
            ),
            [("MCP_NO_READ_ROUTE", "controllers.reports.mcp")],
        ),
        (
            lambda spec: spec["mcp"].update(extend="ghosts"),
            [("MCP_EXTEND_UNKNOWN_IMPORT", "mcp.extend")],
        ),
    ],
    ids=[
        "omit",
        "fallback-unknown",
        "fallback-no-list",
        "fallback-mismatch",
        "fallback-paging",
        "fallback-cycle",
        "collision",
        "ambiguous",
        "ambiguous-only-reads",
        "route-mismatch",
        "no-read",
        "extend",
    ],
)
def test_invalid_hint_is_rejected_at_its_location(mutate, expected):
    assert _errors(mutate) == expected


def test_controller_without_read_routes_and_hint_is_skipped():
    def add_writer(spec):
        _controllers(spec)["reports"] = {
            "base_path": "/reports",
            "routes": {"create": {"service": "risks", "method": "POST", "path": "", "access": "public"}},
        }

    assert "reports" not in {tool.controller for tool in _ir(add_writer).mcp.tools}


def test_mcp_errors_are_reported_with_bulk_errors():
    def break_both(spec):
        _controllers(spec)["risks"]["bulk"]["update"]["fields"] = ["rating"]
        _hint(spec, "riskAssessments")["omit"] = ["rating"]

    assert {code for code, _ in _errors(break_both)} == {"BULK_FIELD_UNKNOWN", "MCP_OMIT_UNKNOWN_FIELD"}


@pytest.mark.parametrize(
    "mutate",
    [
        lambda spec: _controllers(spec)["risks"]["routes"]["list"].update(mcp=False),
        lambda spec: _hint(spec, "risks").update(name="Risks"),
        lambda spec: spec["mcp"].pop("audience"),
        lambda spec: spec["mcp"].update(resource="register"),
        lambda spec: spec["mcp"].update(port=0),
        lambda spec: spec.update(version="0.2"),
    ],
    ids=["route-key", "name-pattern", "required", "resource-url", "port", "v0.2"],
)
def test_schema_rejects_out_of_grammar_keys(mutate):
    assert {code for code, _ in _errors(mutate)} == {"SCHEMA_VALIDATION_ERROR"}
