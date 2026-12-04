from dataclasses import replace
from typing import Any

import httpx
import pytest
from mcp.server.fastmcp.tools import Tool as FastTool
from restmcp.resource import PagingStrategy

from restmcp import (
    DRY_RUN_PROTOCOL,
    BulkOp,
    Choice,
    Paging,
    Resource,
    ResourceToolset,
    RestClient,
    Tool,
    format_path,
)
from tests.conftest import CALLER, Upstream, rest_client, toolset

ORGS = Choice("org_id", "/orgs")
ASSETS = Resource(
    "assets",
    "Assets.",
    path="/orgs/{org_id}/assets",
    item_path="/orgs/{org_id}/assets/{asset_id}",
    omit=frozenset({"secret"}),
    choices=(ORGS,),
)
RISKS = Resource("risks", "Risks.", path="/risks", fallback_paths=("/team-risks", "/my-risks"))
WRITABLE = Resource(
    "assets",
    "Assets.",
    path="/assets",
    writes=(
        BulkOp("update", "/assets/bulk-update", fields=("status", "owner"), max=10),
        BulkOp("delete", "/assets/bulk-delete"),
        BulkOp("create", "/assets/bulk-create"),
    ),
)


ORG_IDS = ["o1", "o2"]


def schema(fn: Any) -> dict[str, Any]:
    return FastTool.from_function(fn).parameters


@pytest.fixture
def orgs(upstream: Upstream) -> Upstream:
    upstream.responses["/api/orgs"] = httpx.Response(200, json={"items": [{"id": "o1"}]})
    return upstream


async def test_choice_miss_is_restricted_without_touching_the_resource(orgs: Upstream) -> None:
    result = await toolset(orgs, ASSETS)["list_assets"](org_id="o2")
    assert result["restricted"] is True
    assert orgs.paths == ["/api/orgs"]


async def test_allowed_choices_are_cached_per_caller(orgs: Upstream) -> None:
    orgs.responses["/api/orgs/o1/assets/a/1"] = httpx.Response(200, json={"id": "a/1"})
    tools = toolset(orgs, ASSETS)
    await tools["list_assets"](org_id="o1")
    await tools["get_assets"](org_id="o1", asset_id="a/1")
    assert orgs.paths == ["/api/orgs", "/api/orgs/o1/assets", "/api/orgs/o1/assets/a/1"]
    assert orgs.requests[-1].url.raw_path == b"/api/orgs/o1/assets/a%2F1"
    assert all(request.headers["authorization"] == CALLER for request in orgs.requests)


class PagedOrgs(Upstream):
    """Answers ``/orgs`` from ``ORG_IDS``, paged by ``offset`` or by the ``after`` token alike."""

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.path != "/api/orgs":
            return super().__call__(request)
        self.requests.append(request)
        params = request.url.params
        start = int(params.get("offset", params.get("after", 0)))
        end = start + int(params["limit"])
        following = str(end) if end < len(ORG_IDS) else None
        return httpx.Response(200, json={"items": [{"id": i} for i in ORG_IDS[start:end]], "next": following})


@pytest.mark.parametrize(("strategy", "pages"), [("offset", 3), ("keyset", 2)])
async def test_choices_read_every_page(strategy: PagingStrategy, pages: int) -> None:
    upstream = PagedOrgs()
    paging = Paging(strategy, default=1, max=1)
    paged = replace(ASSETS, choices=(Choice("org_id", "/orgs", paging=paging),))
    result = await toolset(upstream, paged)["list_assets"](org_id="o2")
    assert "restricted" not in result
    assert upstream.paths == ["/api/orgs"] * pages + ["/api/orgs/o2/assets"]


async def test_scalar_listings_hold_the_choice_values_and_list_as_is(upstream: Upstream) -> None:
    upstream.responses["/api/orgs"] = httpx.Response(200, json=["o1", "o/2"])
    scalar = replace(ASSETS, choices=(Choice("org_id", "/orgs", key=None),))
    tools = toolset(upstream, scalar, Resource("orgs", "Orgs.", path="/orgs"))
    assert (await tools["list_assets"](org_id="o3"))["restricted"] is True
    assert "restricted" not in await tools["list_assets"](org_id="o/2")
    assert await tools["list_orgs"]() == {"items": ["o1", "o/2"]}


async def test_omitted_fields_are_stripped_from_list_and_get(orgs: Upstream) -> None:
    record = {"id": "a1", "secret": "x"}
    orgs.responses["/api/orgs/o1/assets"] = httpx.Response(200, json=[record])
    orgs.responses["/api/orgs/o1/assets/a1"] = httpx.Response(200, json=record)
    tools = toolset(orgs, ASSETS)
    assert await tools["list_assets"](org_id="o1") == {"items": [{"id": "a1"}]}
    assert await tools["get_assets"](org_id="o1", asset_id="a1") == {"id": "a1"}


async def test_fallback_paths_are_tried_in_order(upstream: Upstream) -> None:
    upstream.responses["/api/risks"] = httpx.Response(403)
    upstream.responses["/api/team-risks"] = httpx.Response(403)
    upstream.responses["/api/my-risks"] = httpx.Response(200, json=[{"id": "r1"}])
    assert await toolset(upstream, RISKS)["list_risks"]() == {"items": [{"id": "r1"}]}
    assert upstream.paths == ["/api/risks", "/api/team-risks", "/api/my-risks"]


async def test_fallback_stops_at_the_first_allowed_path(upstream: Upstream) -> None:
    await toolset(upstream, RISKS)["list_risks"]()
    assert upstream.paths == ["/api/risks"]


async def test_only_the_last_refusal_is_restricted(upstream: Upstream) -> None:
    for path in ("/api/risks", "/api/team-risks", "/api/my-risks"):
        upstream.responses[path] = httpx.Response(403)
    assert (await toolset(upstream, RISKS)["list_risks"]())["restricted"] is True
    assert len(upstream.requests) == 3


@pytest.mark.parametrize(
    ("paging", "arguments", "query"),
    [
        (None, {}, {}),
        (Paging("offset", 50, 200), {}, {"limit": "50", "offset": "0"}),
        (Paging("offset", 50, 200), {"limit": 10, "offset": 20}, {"limit": "10", "offset": "20"}),
        (Paging("keyset", 25, 100), {}, {"limit": "25"}),
        (Paging("keyset", 25, 100), {"after": "tok"}, {"limit": "25", "after": "tok"}),
        (Paging("keyset", 25, 100, ("name", "-name")), {"sort": "-name"}, {"limit": "25", "sort": "-name"}),
    ],
)
async def test_paging_arguments_reach_the_query(
    upstream: Upstream, paging: Paging | None, arguments: dict[str, Any], query: dict[str, str]
) -> None:
    await toolset(upstream, Resource("items", "Items.", path="/items", paging=paging))["list_items"](**arguments)
    assert dict(upstream.requests[0].url.params) == query


async def test_paths_keep_their_query_beside_paging_arguments(upstream: Upstream) -> None:
    items = Resource("items", "Items.", path="/items/?kind={kind}", paging=Paging("offset", 50, 200))
    await toolset(upstream, items)["list_items"](kind="a&b")
    assert dict(upstream.requests[0].url.params) == {"kind": "a&b", "limit": "50", "offset": "0"}


@pytest.mark.parametrize(
    ("paging", "properties"),
    [
        (None, set()),
        (Paging("offset", 50, 200), {"limit", "offset"}),
        (Paging("keyset", 25, 100), {"limit", "after"}),
        (Paging("keyset", 25, 100, ("name",)), {"limit", "after", "sort"}),
    ],
)
def test_paging_strategy_shapes_the_schema(
    upstream: Upstream, paging: Paging | None, properties: set[str]
) -> None:
    fn = toolset(upstream, Resource("items", "Items.", path="/items", paging=paging))["list_items"]
    assert set(schema(fn).get("properties", {})) == properties


def test_limit_and_sort_are_bounded_in_the_schema(upstream: Upstream) -> None:
    paging = Paging("keyset", 25, 100, ("name", "-name"))
    fn = toolset(upstream, Resource("items", "Items.", path="/items", paging=paging))["list_items"]
    properties = schema(fn)["properties"]
    assert (properties["limit"]["minimum"], properties["limit"]["maximum"]) == (1, 100)
    assert properties["sort"]["anyOf"][0]["enum"] == ["name", "-name"]


async def test_envelopes_pass_through(upstream: Upstream) -> None:
    envelope = {"items": [{"id": "i1"}], "next": "tok", "hasMore": True}
    upstream.responses["/api/items"] = httpx.Response(200, json=envelope)
    paging = Paging("keyset", 25, 100)
    tools = toolset(upstream, Resource("items", "Items.", path="/items", paging=paging))
    assert await tools["list_items"]() == envelope


def test_list_only_and_item_only_resources(upstream: Upstream) -> None:
    tools = toolset(
        upstream,
        Resource("logs", "Logs.", path="/logs"),
        Resource("profile", "Profile.", item_path="/profile"),
    )
    assert set(tools) == {"list_logs", "get_profile"}


def test_resource_needs_a_path() -> None:
    with pytest.raises(ValueError):
        Resource("nothing", "Nothing.")


def test_bulk_tools_need_allowed_writes(upstream: Upstream) -> None:
    assert set(toolset(upstream, WRITABLE)) == {"list_assets"}
    assert set(toolset(upstream, WRITABLE, allow_writes=True)) == {
        "list_assets",
        "bulk_update_assets",
        "bulk_delete_assets",
        "bulk_create_assets",
    }


async def test_bulk_defaults_to_dry_run(upstream: Upstream) -> None:
    tools = toolset(upstream, WRITABLE, allow_writes=True)
    assert schema(tools["bulk_delete_assets"])["properties"]["dry_run"]["default"] is True
    await tools["bulk_delete_assets"](ids=["a1", "a2"])
    request = upstream.requests[0]
    assert request.url.path == "/api/assets/bulk-delete"
    assert httpx.Response(200, content=request.content).json() == {"ids": ["a1", "a2"], "dryRun": True}


def test_bulk_update_admits_only_declared_fields(upstream: Upstream) -> None:
    spec = next(
        spec
        for spec in ResourceToolset(rest_client(upstream), (WRITABLE,), allow_writes=True).tools()
        if spec.name == "bulk_update_assets"
    )
    parameters = schema(spec.fn)
    patch = parameters["$defs"]["assets_patch"]
    assert set(patch["properties"]) == {"status", "owner"}
    assert patch["additionalProperties"] is False
    assert parameters["properties"]["ids"]["maxItems"] == 10
    assert DRY_RUN_PROTOCOL in spec.description
    assert spec.annotations.destructiveHint is True


async def test_bulk_refusal_is_restricted(upstream: Upstream) -> None:
    upstream.responses["/api/assets/bulk-create"] = httpx.Response(403)
    fn = toolset(upstream, WRITABLE, allow_writes=True)["bulk_create_assets"]
    result = await fn(items=[{"name": "n"}], dry_run=False)
    assert result["restricted"] is True
    assert "nothing was changed" in result["message"]


async def summary(client: RestClient, org_id: str) -> dict[str, Any]:
    assets = await client.get(format_path("/orgs/{org_id}/assets", {"org_id": org_id}))
    return {"org": org_id, "assets": assets}


async def test_bound_tools_receive_the_client_hidden_from_the_schema(upstream: Upstream) -> None:
    spec = ResourceToolset(rest_client(upstream), ()).bind(Tool("summary", "Summary.", summary))
    assert set(schema(spec.fn)["properties"]) == {"org_id"}
    assert await spec.fn(org_id="o1") == {"org": "o1", "assets": []}
    assert spec.annotations.readOnlyHint is True


async def test_bound_tools_check_their_choices_through_the_shared_cache(orgs: Upstream) -> None:
    tools = ResourceToolset(rest_client(orgs), (ASSETS,))
    bound = tools.bind(Tool("summary", "Summary.", summary, choices=(ORGS,))).fn
    listed = {spec.name: spec.fn for spec in tools.tools()}["list_assets"]
    await listed(org_id="o1")
    assert (await bound(org_id="o1"))["org"] == "o1"
    assert (await bound(org_id="o2"))["restricted"] is True
    assert orgs.paths == ["/api/orgs", "/api/orgs/o1/assets", "/api/orgs/o1/assets"]
