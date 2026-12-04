import time
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from restmcp.server import WRITE_NOTE

from restmcp import BulkOp, McpSettings, Product, Resource, Tool, build_server
from tests.conftest import RESOURCE_URL, SCOPE, Upstream

Mint = Callable[..., str]


async def rpc(mcp: httpx.AsyncClient, token: str, method: str, params: dict[str, Any]) -> httpx.Response:
    return await mcp.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/json, text/event-stream",
        },
    )


async def call(mcp: httpx.AsyncClient, token: str, tool: str, **arguments: Any) -> Any:
    response = await rpc(mcp, token, "tools/call", {"name": tool, "arguments": arguments})
    response.raise_for_status()
    return response.json()["result"]["structuredContent"]


async def tool_names(mcp: httpx.AsyncClient, token: str) -> set[str]:
    response = await rpc(mcp, token, "tools/list", {})
    return {tool["name"] for tool in response.json()["result"]["tools"]}


async def test_missing_token_is_challenged_with_metadata_and_scope(mcp: httpx.AsyncClient) -> None:
    response = await mcp.post("/mcp", json={})
    assert response.status_code == 401
    challenge = response.headers["www-authenticate"]
    assert 'resource_metadata="http://127.0.0.1:8001/.well-known/oauth-protected-resource/mcp"' in challenge
    assert f'scope="{SCOPE}"' in challenge


@pytest.mark.parametrize(
    "claims",
    [
        {"aud": "http://127.0.0.1:8001/other"},
        {"iss": "http://127.0.0.1:1/realms/other"},
        {"exp": int(time.time()) - 60},
    ],
    ids=["audience", "issuer", "expired"],
)
async def test_foreign_or_expired_tokens_are_rejected(
    mcp: httpx.AsyncClient, mint: Mint, upstream: Upstream, claims: dict[str, Any]
) -> None:
    response = await rpc(mcp, mint(**claims), "tools/list", {})
    assert response.status_code == 401
    assert upstream.exchanges == []


async def test_token_without_scope_is_refused_as_insufficient(mcp: httpx.AsyncClient, mint: Mint) -> None:
    response = await rpc(mcp, mint(scope="openid"), "tools/list", {})
    assert response.status_code == 403
    assert "insufficient_scope" in response.headers["www-authenticate"]


async def test_protected_resource_metadata_names_the_exact_resource(
    mcp: httpx.AsyncClient, settings: McpSettings
) -> None:
    metadata = (await mcp.get("/.well-known/oauth-protected-resource/mcp")).json()
    assert metadata["resource"] == RESOURCE_URL
    assert metadata["authorization_servers"] == [str(settings.issuer_url)]
    assert metadata["scopes_supported"] == [SCOPE]


async def test_upstream_receives_the_exchanged_token_only(
    mcp: httpx.AsyncClient, mint: Mint, upstream: Upstream
) -> None:
    token = mint()
    await call(mcp, token, "list_assets")
    assert upstream.requests[0].headers["authorization"] == "Bearer upstream-1"
    form = httpx.QueryParams(upstream.exchanges[0].content.decode())
    assert form["subject_token"] == token
    assert form["audience"] == "api"
    assert all(token not in str(request.headers) for request in upstream.requests)


async def test_exchange_is_cached_per_token(mcp: httpx.AsyncClient, mint: Mint, upstream: Upstream) -> None:
    upstream.responses["/api/assets/a1"] = httpx.Response(200, json={"id": "a1"})
    token = mint()
    await call(mcp, token, "list_assets")
    await call(mcp, token, "get_assets", asset_id="a1")
    await call(mcp, mint(sub="user-2"), "list_assets")
    assert len(upstream.exchanges) == 2
    assert [r.headers["authorization"] for r in upstream.requests] == [
        "Bearer upstream-1",
        "Bearer upstream-1",
        "Bearer upstream-2",
    ]


async def test_whoami_reads_the_verified_token(mcp: httpx.AsyncClient, mint: Mint, upstream: Upstream) -> None:
    assert await call(mcp, mint(), "whoami") == {
        "sub": "user-1",
        "email": "user@example.test",
        "organization": {"acme": {}},
        "roles": ["member"],
        "scopes": ["openid", SCOPE],
    }
    assert upstream.requests == upstream.exchanges == []


@pytest.fixture
def product() -> Product:
    async def ping(name: str) -> dict[str, str]:
        return {"pong": name}

    return Product(
        "test",
        "Test product.",
        (
            Resource(
                "assets",
                "Assets.",
                path="/assets",
                item_path="/assets/{asset_id}",
                writes=(BulkOp("delete", "/assets/bulk-delete"),),
            ),
        ),
        (Tool("ping", "Echo.", ping),),
    )


async def test_bulk_tools_are_absent_unless_writes_are_allowed(mcp: httpx.AsyncClient, mint: Mint) -> None:
    assert await tool_names(mcp, mint()) == {"list_assets", "get_assets", "ping", "whoami"}


async def test_custom_tools_are_served(mcp: httpx.AsyncClient, mint: Mint) -> None:
    assert await call(mcp, mint(), "ping", name="x") == {"pong": "x"}


async def test_allowed_writes_add_bulk_tools_and_instructions(
    product: Product, settings: McpSettings, upstream: Upstream
) -> None:
    server = build_server(product, settings.model_copy(update={"allow_writes": True}))
    assert "bulk_delete_assets" in {tool.name for tool in await server.list_tools()}
    assert server.instructions is not None and server.instructions.endswith(WRITE_NOTE)
