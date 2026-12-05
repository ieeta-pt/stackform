---
title: MCP server
description: How the root mcp block and per-controller mcp hints describe an MCP server whose tools read and bulk-write through the REST API, the rules deriving each tool, the validation errors, and the mcp build target that generates the server.
---

A root `mcp` block describes an MCP server for the API. Every tool call goes
through the REST API with the caller's exchanged token, so the API's access
rules stay the only place access is decided. That is why a readable controller
becomes a tool unless it opts out.

```yaml
mcp:
  name: register
  instructions: |
    Risk register. Read tools are safe.
  resource: https://register.example.com/mcp
  api: http://localhost:8000/api/v1
  issuer: https://auth.example.com/realms/register
  scope: mcp:register
  client: register-mcp
  audience: register
  port: 8001
  writes: false
  extend: extras
```

| Key | Type | Meaning |
| --- | --- | --- |
| `name` | `^[a-z][a-z0-9_]*$`, required | Server name. The generated package is `<name>_mcp` |
| `instructions` | string | Server instructions shown to the model |
| `resource` | `http(s)` URL, required | RFC 9728 protected resource URL |
| `api` | `http(s)` URL | Base URL of the REST API, including its prefix. The default is the Docker bundle's `app` service, `http://app:<deploy.port><api prefix>` |
| `issuer` | `http(s)` URL | Issuer of the authorization server, checked against the token `iss` claim |
| `scope` | string, required | Scope advertised in the protected resource metadata and required on incoming tokens |
| `client` | string, required | Confidential client that exchanges the caller's token for an API token |
| `audience` | string, required | Audience requested for the API token |
| `port` | integer 1-65535 | Listen port. The default is 8000 |
| `writes` | boolean | Ceiling for bulk tools. The default is `false` |
| `extend` | `imports` alias | [Vendored package](vendored-imports.md) exporting extra `RESOURCES` and `TOOLS` |

Every URL and id is a default. `<NAME>_MCP_*` environment variables override
them at runtime, for example to point a staging server at another audience.
Without `api`, the server needs `<NAME>_MCP_API_URL` to start, unless a
`deploy:` section with `runtime: docker` derives it; without `issuer`,
`<NAME>_MCP_ISSUER_URL`.

## Controller hints

A controller's `mcp` key is `false` or an object. All object keys are optional.

```yaml
controllers:
  auditLogs:
    mcp: false
  risks:
    mcp:
      description: Risks in the caller's register.
      fallback: [myRisks]
  myRisks:
    mcp: false
  riskAssessments:
    mcp:
      name: assessments
      omit: [notes]
```

| Key | Meaning |
| --- | --- |
| `false` | The controller is not exposed |
| `description` | Tool description. The default is `"<Stem in words> visible to the caller."` |
| `omit` | Entity fields stripped from every returned record |
| `fallback` | Controllers whose list route is tried in order after the list route answers 403. Each must list the same entity with the same path placeholders and pagination, because the tool sends every path the same paging arguments |
| `name` | Tool name stem. The default is the controller name in snake_case |

Routes have no `mcp` key: a tool maps to one controller, and the rules below
choose its routes.

## Deriving tools

Each controller not set to `mcp: false` is read in declaration order:

1. **List route.** A `GET` route running `list` with no record parameter. When
   there are several, the one on the controller's `base_path` wins. If none or
   more than one does, the spec fails with `MCP_AMBIGUOUS_ROUTE`.
2. **Get route.** A `GET` route running `get` whose last path placeholder is its
   record parameter, chosen among several the same way. It must serve the list
   route's entity, or the spec fails with `MCP_ROUTE_MISMATCH`.
3. A controller with neither route has no tool. That is an error,
   `MCP_NO_READ_ROUTE`, only when the controller has a hint object.
4. **Names.** The tools are `list_<stem>`, `get_<stem>` and `bulk_<op>_<stem>`.
   Stems must be unique.
5. **Arguments.** Path placeholders keep the spec's names (`riskId`, `id`).
   Paging arguments (`limit` plus `offset` or `after`) follow the route's
   [pagination](pagination.md); the declared `sort` is the fixed server order.
   A route without pagination takes none.
6. **Bulk.** Every [bulk route](bulk.md) of the controller becomes a
   `bulk_<op>_<stem>` tool, registered only when `writes` is true and the
   runtime allows writes. Single-record create, update and delete routes are
   never exposed.
7. **Order.** Tools follow controller declaration order, then the `extend`
   package's resources.

A fallback controller is usually `mcp: false` itself: its list route serves the
tool after a 403 instead of being a tool of its own.

## Build target

`stackform build api.yaml mcp -o ./target` writes the server as its own
project. `all` writes it too when the spec declares `mcp:`; `mcp` without the
block fails with `MCP_NOT_DECLARED`. The server talks HTTP to the API, so it
works whichever `-t` backend serves the spec.

```
target/mcp/
  pyproject.toml          # "<name>-mcp", depends on restmcp, script "<name>-mcp"
  Dockerfile              # python:3.13-slim, uv sync --locked, non-root, EXPOSE <port>, CMD ["<name>-mcp"]
  src/<name>_mcp/
    product.py            # PRODUCT = Product(name=..., instructions=..., resources=(Resource(...), ...))
    settings.py           # Settings(McpSettings), env prefix <NAME>_MCP_, defaults from the mcp block
    __main__.py           # main(): serve(PRODUCT, Settings)
    <extend package>/     # only with extend
```

The generated code is data: one `Product` holding a `Resource` per tool, with
paths relative to the API prefix, so `api` and `<NAME>_MCP_API_URL` are the
API URL including it, such as `http://localhost:8000/api/v1`. All behaviour lives in
[restmcp](https://github.com/ieeta-pt/stackform/tree/main/restmcp), whose
README lists the remaining settings and the tools each resource yields. With
`writes: false`, resources carry no bulk writes whatever `ALLOW_WRITES` says.

With `extend`, the vendored package must export `RESOURCES: tuple[Resource, ...]`
and may export `TOOLS: tuple[Tool, ...]`. Its resources follow the derived
ones, and its `requires` join the project's dependencies. The package ships
with the MCP server only: the backend neither vendors it nor installs its
`requires`, and no handler may name it.

The image installs exactly what `uv.lock` pins, so lock the project once with
`uv lock --project target/mcp` and keep the lockfile under version control.
Rebuilding never touches it; after a change to the dependencies the image
build fails until the lockfile is refreshed.

With a Docker [`deploy:`](deploy.md) section, the bundle runs the server as
an `mcp` compose service next to the backend.

`stackform run` does not serve the MCP server: it is a separate OAuth resource
server that needs an authorization server and a token-exchange client. The dev
loop runs both:

```sh
stackform run api.yaml
stackform build api.yaml mcp -o ./target
uv run --project target/mcp <name>-mcp
```

## Validation errors

| Code | Cause |
| --- | --- |
| `MCP_AMBIGUOUS_ROUTE` | Several list or get routes, and not exactly one on the base path |
| `MCP_ROUTE_MISMATCH` | The list and get routes serve different entities |
| `MCP_NO_READ_ROUTE` | A hint on a controller with neither a list nor a get route |
| `MCP_OMIT_UNKNOWN_FIELD` | An `omit` entry is not a field of the controller's entity |
| `MCP_FALLBACK_UNKNOWN` | A `fallback` entry names no controller |
| `MCP_FALLBACK_NO_LIST_ROUTE` | The fallback controller has no list route, or several and not exactly one on its base path |
| `MCP_FALLBACK_MISMATCH` | The fallback lists another entity, takes other path placeholders or pagination, or the controller has no list route |
| `MCP_FALLBACK_CYCLE` | Following fallbacks leads back to the controller |
| `MCP_TOOL_COLLISION` | Two controllers share a tool stem |
| `MCP_EXTEND_UNKNOWN_IMPORT` | `extend` is not an `imports` alias |

These errors are reported together with the bulk and file-route errors.
