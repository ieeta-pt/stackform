"""The runtime bridge that turns an MCP tool call into a request to the generated REST API."""

import json

import httpx
import pytest

from yaml_api_generator.runtime.mcp_bridge import ApiBridge, Operation, Tool


def _tool(method: str, path: str, *path_params: str) -> Tool:
    return Tool("tool", "", {"type": "object"}, Operation(method, path, path_params))


def _recording_bridge(requests: list[httpx.Request]) -> ApiBridge:
    def api(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"ok": True})

    return ApiBridge(httpx.AsyncClient(transport=httpx.MockTransport(api), base_url="http://api.test"))


def test_url_quotes_each_path_parameter_as_one_segment():
    operation = Operation("GET", "/api/posts/{slug}/comments/{id}", ("slug", "id"))

    assert operation.url({"slug": "a b/c", "id": 7}) == "/api/posts/a%20b%2Fc/comments/7"


@pytest.mark.parametrize(
    ("authorization", "forwarded"),
    [("Bearer token", "Bearer token"), (None, None)],
)
async def test_call_forwards_the_caller_authorization_unchanged(authorization, forwarded):
    requests: list[httpx.Request] = []

    await _recording_bridge(requests).call(_tool("GET", "/api/posts"), {}, authorization)

    assert requests[0].headers.get("authorization") == forwarded


async def test_call_sends_query_and_body_to_the_route():
    requests: list[httpx.Request] = []
    tool = _tool("PATCH", "/api/posts/{id}", "id")

    response = await _recording_bridge(requests).call(
        tool, {"id": "42", "query": {"dry": "1"}, "body": {"title": "New"}}, None
    )

    request = requests[0]
    assert (request.method, str(request.url)) == ("PATCH", "http://api.test/api/posts/42?dry=1")
    assert json.loads(request.content) == {"title": "New"}
    assert response.json() == {"ok": True}


async def test_call_without_body_sends_no_content():
    requests: list[httpx.Request] = []

    await _recording_bridge(requests).call(_tool("DELETE", "/api/posts/{id}", "id"), {"id": "1"}, None)

    assert requests[0].content == b""
