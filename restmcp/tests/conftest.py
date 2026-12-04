import json
import threading
import time
from collections.abc import AsyncIterator, Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm

from restmcp import (
    BulkOp,
    McpSettings,
    Product,
    Resource,
    ResourceToolset,
    RestClient,
    Tool,
    build_server,
)

KID = "test-key"
SCOPE = "mcp:test"
RESOURCE_URL = "http://127.0.0.1:8001/mcp"
API_URL = "http://api.test/api"
CALLER = "Bearer caller"
TOKEN_PATH = "/protocol/openid-connect/token"

PRIVATE_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


class Upstream:
    """Mock of both the API and the token endpoint: records requests and answers by path."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.exchanges: list[httpx.Request] = []
        self.responses: dict[str, httpx.Response] = {}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith(TOKEN_PATH):
            self.exchanges.append(request)
            token = f"upstream-{len(self.exchanges)}"
            granted = httpx.Response(200, json={"access_token": token, "expires_in": 300})
            return self.responses.get(request.url.path, granted)
        self.requests.append(request)
        return self.responses.get(request.url.path, httpx.Response(200, json=[]))

    @property
    def paths(self) -> list[str]:
        return [request.url.path for request in self.requests]


@pytest.fixture
def upstream() -> Upstream:
    return Upstream()


def rest_client(upstream: Upstream, authorization: str = CALLER) -> RestClient:
    async def authorize() -> str:
        return authorization

    return RestClient(API_URL, authorize, transport=httpx.MockTransport(upstream))


def toolset(
    upstream: Upstream, *resources: Resource, allow_writes: bool = False
) -> dict[str, Callable[..., Any]]:
    return {
        spec.name: spec.fn
        for spec in ResourceToolset(rest_client(upstream), resources, allow_writes).tools()
    }


class Jwks(BaseHTTPRequestHandler):
    """Serves the test key and counts the key set fetches."""

    fetches = 0
    body = json.dumps(
        {"keys": [{**json.loads(RSAAlgorithm.to_jwk(PRIVATE_KEY.public_key())), "kid": KID, "alg": "RS256"}]}
    ).encode()

    def do_GET(self) -> None:
        type(self).fetches += 1
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(self.body)

    def log_message(self, *_: Any) -> None:
        pass


@pytest.fixture(scope="session")
def issuer() -> Iterator[str]:
    """A realm whose JWKS endpoint serves the test key."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), Jwks)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/realms/test"
    server.shutdown()


@pytest.fixture
def mint(issuer: str) -> Callable[..., str]:
    def mint(key: Any = PRIVATE_KEY, algorithm: str = "RS256", kid: str = KID, **overrides: Any) -> str:
        claims = {
            "iss": issuer,
            "aud": RESOURCE_URL,
            "sub": "user-1",
            "azp": "mcp-client",
            "exp": int(time.time()) + 600,
            "scope": f"openid {SCOPE}",
            "email": "user@example.test",
            "organization": {"acme": {}},
            "realm_access": {"roles": ["member"]},
        } | overrides
        return jwt.encode(claims, key, algorithm=algorithm, headers={"kid": kid})

    return mint


@pytest.fixture
def settings(issuer: str) -> McpSettings:
    return McpSettings(
        api_url=API_URL,
        resource_url=RESOURCE_URL,
        issuer_url=issuer,
        client_id="mcp-server",
        client_secret="secret",
        audience="api",
        scope=SCOPE,
    )


@pytest.fixture
def product() -> Product:
    async def ping(name: str) -> dict[str, str]:
        return {"pong": name}

    async def peek(client: RestClient) -> dict[str, Any]:
        return {"guarded": await client.get("/guarded")}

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
        (Tool("ping", "Echo.", ping), Tool("peek", "Reads a guarded endpoint.", peek)),
    )


@pytest.fixture
async def mcp(
    product: Product, settings: McpSettings, upstream: Upstream
) -> AsyncIterator[httpx.AsyncClient]:
    """An HTTP client talking to the streamable-HTTP app of the product's server."""
    app = build_server(product, settings, httpx.MockTransport(upstream)).streamable_http_app()
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8001") as client,
    ):
        yield client
