---
title: MCP server
description: "A root `mcp:` block makes `stackform build` generate a Model Context Protocol server that serves every route of the generated REST API as a tool."
---

# MCP server

A root `mcp:` block makes `stackform build` (with `all`) write a
[Model Context Protocol](https://modelcontextprotocol.io) server into
`<output>/mcp`. It lets an MCP client, such as an AI assistant, call the
generated REST API through tools. The server holds no data and no business rules
of its own: each tool call becomes one HTTP request to the running API, which
still enforces every access rule.

```yaml
mcp:
  port: 8001   # optional; default: api.port + 1
```

`mcp: {}` turns the server on with the default port. `stackform build spec.yaml mcp`
builds the server on its own, with or without the block.

| Key | Type | Default | Description |
|-----|------|---------|-------------|
| `port` | integer (1-65535) | `api.port + 1` | Port the server binds to unless `MCP_PORT` overrides it. |

## Tools

The server serves one tool per API route.

- **Name.** `<collection>_<operation>`, for example `posts_list` or
  `users_delete`. When two routes would share a name, the literal segments of
  their paths tell them apart: `POST /posts` stays `posts_create` and
  `POST /posts/drafts` becomes `posts_create_drafts`.
- **Description.** The method, the path and the operation, for example
  `GET /api/posts/{slug}: the get operation on posts`.
- **Input schema.** An object with:
  - one string property per path parameter, all required;
  - `query`, on `GET` routes: string query parameters such as filters and
    pagination;
  - `body`, on routes that take one: the JSON Schema of the model the
    development server validates that route's body with. It is required when
    the route has a body model.

  The server checks the arguments against this schema before it calls the API.
  Arguments that do not match fail the tool call without reaching the API.

Some routes produce no tool:

- **Login routes** issue credentials. An MCP caller already has its own.
- **Refresh routes** only exist to rotate a session.
- **File routes** take multipart uploads and return raw bytes, which a JSON tool
  call cannot carry. JSON routes on an entity with file fields still produce
  tools.

A tool call returns the API's response body as text. An error status
(4xx or 5xx) returns a failed tool call, so the model sees the API's error and
can react to it.

## Output

| File | Content |
|------|---------|
| `server.py` | The server: the tool table, the tool handlers, and the HTTP app |
| `mcp_bridge.py` | Turns a tool call into a request to the API |
| `requirements.txt` | `mcp`, `httpx`, `jsonschema` and `uvicorn`, plus `starlette` and `pyjwt[crypto]` for `trust: idp` specs |
| `idp_auth.py` | `trust: idp` specs only: the same IdP token verifier the FastAPI backend ships |

## Running

```bash
stackform build myapp.yaml
pip install -r target/mcp/requirements.txt
python target/mcp/server.py
```

The server uses the streamable HTTP transport at `/mcp` and is stateless. Each
request stands alone, so the server can run as several replicas behind a load
balancer. Point the MCP client at `http://<MCP_HOST>:<MCP_PORT>/mcp`.

| Variable | Default | Description |
|----------|---------|-------------|
| `API_URL` | `http://localhost:<api.port>` | Origin of the generated REST API. Tool paths already include `api.basePath` and `api.version`. |
| `MCP_HOST` | `127.0.0.1` | Host the server binds to. With a loopback host, the server also rejects requests whose `Host` header is not loopback (DNS-rebinding protection). |
| `MCP_PORT` | `mcp.port` | Port the server binds to. |
| `MCP_RESOURCE_URL` | `http://<MCP_HOST>:<MCP_PORT>/mcp` | `trust: idp` specs only. The public URL of the MCP endpoint, as clients reach it. |

### Docker deploy

With an `mcp:` block and `deploy.runtime: docker`, the deploy bundle adds
`mcp/Dockerfile` and an `mcp` service to `docker-compose.yml`, so
`docker compose up` starts the server next to the API. The service sets:

| Variable | Compose value |
|----------|---------------|
| `API_URL` | `${API_URL:-http://app:<deploy.port>}` |
| `MCP_HOST` | `0.0.0.0` |
| `MCP_PORT` | `${MCP_PORT:-<mcp.port>}`, also published on the host |
| `MCP_RESOURCE_URL` | `${MCP_RESOURCE_URL:-http://localhost:<mcp.port>/mcp}`, `trust: idp` specs only |

Override `MCP_RESOURCE_URL` with the public URL once the server sits behind a
domain or proxy.

## Authentication

The server forwards the caller's `Authorization` header unchanged on every API
request. The API then authenticates the caller exactly as it would a direct
request, with app sessions, API keys or IdP tokens.

### `trust: idp` specs

When the spec has a [`trust: idp`](./verify-idp.md) provider, the server is an
OAuth protected resource in its own right:

- It serves [RFC 9728](https://www.rfc-editor.org/rfc/rfc9728) protected-resource
  metadata at `/.well-known/oauth-protected-resource/mcp`. The metadata names
  `MCP_RESOURCE_URL` as the resource and each `trust: idp` provider's issuer as an
  authorization server. MCP clients read it to find out where to sign in.
- A request without a valid bearer token gets `401` with a `WWW-Authenticate`
  header that points to that metadata.
- A token is verified the same way the backend verifies it (signature, `kid`,
  required claims, expiry and issuer), except for the audience: the token's `aud`
  must contain `MCP_RESOURCE_URL`. A token issued only to the API client is
  rejected. This stops a token meant for another service from being replayed
  against the MCP server.

The verified token is then forwarded to the API, so the API must accept it as
well. Set the provider's `audiences` to include `MCP_RESOURCE_URL`, and configure
the IdP to put both audiences in the token. On Keycloak, add a second Audience
mapper (see [Keycloak: putting the API in `aud`](./verify-idp.md#keycloak-putting-the-api-in-aud)).

When a provider sets only `discovery_url`, its issuer is taken to be that URL
without `/.well-known/openid-configuration`. Set `issuer` explicitly when the
IdP's issuer differs.

Specs without a `trust: idp` provider verify nothing in the MCP server. The API
remains the only place where callers are authenticated.
