"""The generated MCP server, imported from the generated tree and driven in-process and over streamable HTTP."""

import importlib
import json
import sys
import time
from pathlib import Path
from types import ModuleType
from unittest.mock import patch

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from mcp import Client

from yaml_api_generator.generators.mcp.generator import generate_mcp
from yaml_api_generator.parsers.yaml_parser import load_and_generate_ir
from yaml_api_generator.runtime.mcp_bridge import ApiBridge
from tests.conftest import VALID_DIR

V03_EXAMPLES = Path(__file__).parents[2] / "examples" / "v03"
IDP_SPEC = VALID_DIR / "auth-oidc-idp.yaml"
OPEN_SPEC = V03_EXAMPLES / "crud-pagination" / "spec.yaml"
GENERATED_IDP_AUTH = Path(__file__).parents[2] / "src/yaml_api_generator/generators/backend/fastapi/static/idp_auth.py"
ISSUER = "https://kc.example.com/realms/main"
DISCOVERY_URL = "http://localhost:8080/.well-known/openid-configuration"
JWKS_URI = "https://kc.example.com/jwks"
RESOURCE_URL = "http://127.0.0.1:8001/mcp"
SIGNING_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
MCP_HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}


def _generate(spec: Path, output: Path) -> Path:
    generate_mcp(load_and_generate_ir(str(spec)).ir, output)
    return output


def _import_server(directory: Path) -> ModuleType:
    """Imports ``server`` from ``directory`` without leaving its generated modules in ``sys.modules``."""
    with patch.dict(sys.modules), patch.object(sys, "path", [str(directory), *sys.path]):
        return importlib.import_module("server")


def _recording_api(server: ModuleType) -> list[httpx.Request]:
    requests: list[httpx.Request] = []

    def api(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"id": "1"})

    server.bridge = ApiBridge(httpx.AsyncClient(transport=httpx.MockTransport(api), base_url="http://api.test"))
    return requests


async def _post(server: ModuleType, payload: dict, headers: dict[str, str]) -> httpx.Response:
    async with server.app.router.lifespan_context(server.app):
        transport = httpx.ASGITransport(server.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:8001") as client:
            return await client.post("/mcp", json=payload, headers={**MCP_HEADERS, **headers})


async def _call_tool(server: ModuleType, name: str, arguments: dict, headers: dict[str, str]) -> httpx.Response:
    payload = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments}}
    return await _post(server, payload, headers)


def _result(response: httpx.Response) -> dict:
    data = next(line for line in response.text.splitlines() if line.startswith("data: "))
    return json.loads(data.removeprefix("data: "))["result"]


def _token(audience: str) -> str:
    claims = {"iss": ISSUER, "aud": audience, "sub": "alice", "exp": int(time.time()) + 300}
    return jwt.encode(claims, SIGNING_KEY, algorithm="RS256", headers={"kid": "k1"})


@pytest.fixture(scope="module")
def open_tree(tmp_path_factory) -> Path:
    return _generate(OPEN_SPEC, tmp_path_factory.mktemp("open"))


@pytest.fixture(scope="module")
def idp_tree(tmp_path_factory) -> Path:
    return _generate(IDP_SPEC, tmp_path_factory.mktemp("idp"))


@pytest.fixture
def open_server(open_tree) -> ModuleType:
    """A fresh import per test: a streamable HTTP session manager runs only once."""
    return _import_server(open_tree)


@pytest.fixture
def idp_server(idp_tree) -> ModuleType:
    server = _import_server(idp_tree)
    jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(SIGNING_KEY.public_key()))
    server.idp_auth._discovery_cache[DISCOVERY_URL] = {"issuer": ISSUER, "jwks_uri": JWKS_URI}
    server.idp_auth._jwks_cache[JWKS_URI] = jwt.PyJWKSet.from_dict({"keys": [{**jwk, "kid": "k1", "alg": "RS256"}]})
    return server


def test_writes_server_bridge_and_requirements(tmp_path):
    output = _generate(OPEN_SPEC, tmp_path / "mcp")

    assert sorted(path.name for path in output.iterdir()) == ["mcp_bridge.py", "requirements.txt", "server.py"]
    assert "mcp>=2,<3" in (output / "requirements.txt").read_text().splitlines()


@pytest.mark.parametrize(
    ("block", "port"),
    [("", 8001), ("mcp: {}", 8001), ("mcp: { port: 9300 }", 9300)],
    ids=["no-block", "default-port", "declared-port"],
)
def test_server_binds_the_mcp_port_unless_overridden(tmp_path, block, port):
    spec = tmp_path / "spec.yaml"
    spec.write_text(f"{OPEN_SPEC.read_text()}\n{block}\n")

    server = (_generate(spec, tmp_path / "mcp") / "server.py").read_text()

    assert f'MCP_PORT = int(os.environ.get("MCP_PORT", "{port}"))' in server


def test_idp_spec_ships_a_copy_of_the_backend_idp_verifier(tmp_path):
    output = _generate(IDP_SPEC, tmp_path / "mcp")

    assert (output / "idp_auth.py").read_text() == GENERATED_IDP_AUTH.read_text()
    assert "pyjwt[crypto]" in (output / "requirements.txt").read_text().splitlines()


async def test_server_lists_one_tool_per_route(open_server):
    async with Client(open_server.server) as client:
        tools = (await client.list_tools()).tools

    assert [tool.name for tool in tools] == [
        "articles_list", "articles_create", "articles_list_feed", "articles_create_feed", "articles_get",
        "articles_update", "articles_delete", "articles_get_feed", "articles_update_feed", "articles_delete_feed",
    ]


async def test_tool_call_forwards_the_caller_authorization_to_the_api(open_server):
    requests = _recording_api(open_server)

    response = await _call_tool(open_server, "articles_get", {"id": "7"}, {"Authorization": "Bearer caller"})

    assert _result(response) == {"content": [{"type": "text", "text": '{"id":"1"}'}], "isError": False}
    assert [(r.method, r.url.path, r.headers["authorization"]) for r in requests] == [
        ("GET", "/api/articles/7", "Bearer caller"),
    ]


async def test_arguments_outside_the_input_schema_fail_the_tool_call(open_server):
    requests = _recording_api(open_server)

    response = await _call_tool(open_server, "articles_get", {}, {})

    assert _result(response)["isError"] is True
    assert requests == []


async def test_idp_server_serves_protected_resource_metadata(idp_server):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(idp_server.app), base_url="http://127.0.0.1:8001") as client:
        response = await client.get("/.well-known/oauth-protected-resource/mcp")

    assert response.json()["resource"] == RESOURCE_URL
    assert response.json()["authorization_servers"] == [ISSUER]


async def test_idp_server_accepts_a_token_issued_for_its_resource_url(idp_server):
    requests = _recording_api(idp_server)
    token = _token(RESOURCE_URL)

    response = await _call_tool(idp_server, "users_get", {"id": "1"}, {"Authorization": f"Bearer {token}"})

    assert _result(response)["isError"] is False
    assert requests[0].headers["authorization"] == f"Bearer {token}"


@pytest.mark.parametrize("headers", [{}, {"Authorization": f"Bearer {_token('my-app')}"}])
async def test_idp_server_rejects_a_token_not_issued_for_its_resource_url(idp_server, headers):
    requests = _recording_api(idp_server)

    response = await _call_tool(idp_server, "users_get", {"id": "1"}, headers)

    assert response.status_code == 401
    assert "resource_metadata=" in response.headers["www-authenticate"]
    assert requests == []
