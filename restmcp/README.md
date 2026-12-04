# restmcp

Shared runtime for product MCP servers. A product declares its REST resources in a table;
restmcp turns them into MCP tools and serves them as an OAuth 2.1 protected resource over
stateless streamable HTTP.

- Incoming tokens are verified against the issuer's JWKS, and their `aud` must name this server.
- The upstream API never sees the caller's MCP token: each one is exchanged (RFC 8693) for a
  token aimed at the API, and the API stays the sole authority on what the caller may see.

## Install

restmcp is versioned on its own and published as tags `restmcp-vX.Y.Z` of this repository.

```sh
uv add "restmcp @ git+https://github.com/ieeta-pt/stackform@restmcp-v0.1.0#subdirectory=restmcp"
```

## Usage

```python
from typing import Any

from restmcp import BulkOp, Choice, McpSettings, Paging, Product, Resource, RestClient, Tool, format_path, serve


class Settings(McpSettings, env_prefix="TRUSTRISK_MCP_"):
    pass


ORG = Choice("org_id", "/orgs")


async def risk_matrix(client: RestClient, org_id: str) -> dict[str, Any]:
    return await client.get(format_path("/orgs/{org_id}/risk-matrix", {"org_id": org_id}))


PRODUCT = Product(
    name="trustrisk",
    instructions="Risk register of the caller's organizations.",
    resources=(
        Resource("organizations", "Organizations the caller belongs to.", path="/orgs"),
        Resource(
            "risks",
            "Risks of one organization.",
            path="/orgs/{org_id}/risks",
            item_path="/orgs/{org_id}/risks/{risk_id}",
            fallback_paths=("/orgs/{org_id}/my-risks",),
            paging=Paging("keyset", default=50, max=200, sort=("name", "-name")),
            omit=frozenset({"internalNotes"}),
            choices=(ORG,),
            writes=(BulkOp("update", "/orgs/{org_id}/risks/bulk/update", fields=("status", "ownerId")),),
        ),
    ),
    tools=(Tool("risk_matrix", "The organization's risk matrix.", risk_matrix, choices=(ORG,)),),
)

if __name__ == "__main__":
    serve(PRODUCT, Settings)
```

`build_server(product, settings, transport=None)` returns the FastMCP server without running
it. The optional `httpx` transport carries both the API and the token-exchange requests, so
tests can mock both.

## Settings

Every field is read from `<prefix><FIELD>`, for example `TRUSTRISK_MCP_API_URL`.

| Field | Default | Meaning |
| --- | --- | --- |
| `API_URL` | required | Base URL of the upstream REST API |
| `RESOURCE_URL` | required | Canonical MCP URL: the PRM `resource`, the `aud` tokens must carry, and the served path |
| `ISSUER_URL` | required | Realm URL, checked against `iss` |
| `KEYCLOAK_URL` | unset | Backchannel base for the JWKS and token endpoints, when the server cannot reach the issuer URL |
| `CLIENT_ID` | required | Confidential client that performs the token exchange |
| `CLIENT_SECRET` | required | Secret of `CLIENT_ID` |
| `AUDIENCE` | required | Audience requested for upstream tokens |
| `SCOPE` | required | Scope required on incoming tokens, advertised in the PRM and in challenges |
| `HOST` / `PORT` | `0.0.0.0` / `8000` | Listen address |
| `TIMEOUT` | `30` | Seconds per upstream request |
| `ALLOW_WRITES` | `false` | Registers the bulk write tools |
| `LOG_LEVEL` | `INFO` | `DEBUG` to `CRITICAL` |

## Tools

| Tool | Registered when | Arguments |
| --- | --- | --- |
| `list_<name>` | `path` is set | placeholders of `path`, then the paging arguments |
| `get_<name>` | `item_path` is set | placeholders of `item_path` |
| `bulk_<op>_<name>` | `ALLOW_WRITES` and the op is in `writes` | placeholders of the bulk path, the payload, `dry_run` |
| custom tools | always | parameters of `fn`, minus those annotated `RestClient` |
| `whoami` | always | none |

- Every result is a JSON object. A list answers `{items, ...}`: upstream envelopes pass
  through (`{items, limit, offset, total}` or `{items, next, hasMore, total}`), and a bare
  array is wrapped as `{items}`.
- Paging arguments follow `Paging.strategy`:
  - `offset`: `limit` and `offset`.
  - `keyset`: `limit` and `after`.
  - With `Paging.sort`, a `sort` argument restricted to those values.
  - Without `paging`, the tool takes no paging arguments.
- `omit` strips fields from every listed item and from the single item.
- An upstream 403 answers `{restricted: true, status: 403, message}`, which the model is told
  never to report as an empty list. This holds for custom tools too, so their `fn` should
  return a JSON object. `fallback_paths` are tried in order after `path` answers 403, and only
  the last refusal is restricted.
- A `Choice` restricts an argument to the `key` values of the caller's own listing of
  `path`, or to the listed values themselves when `key` is `None`. A value outside it is
  restricted without calling the resource. With `Choice.paging`, every page is read, `max`
  records at a time. Listings are cached per caller for five minutes. Custom tools declare
  `choices` too and share that cache; `format_path` fills their paths, percent-encoding each
  value as the generated tools do.
- `whoami` reads subject, email, organization, realm roles and scopes from the verified token,
  without calling the API.

### Bulk writes

- Each bulk route runs the single-record route once per item, with the same checks, and
  answers `{dryRun, summary, results}` with one status per record.
- `update` takes `ids` and a `patch` whose schema admits only `BulkOp.fields`. `delete` takes
  `ids`. `create` takes `items`. Each takes at most `BulkOp.max` entries, and ids must be
  distinct.
- `dry_run` defaults to `true`. A dry run authorizes and validates every record without
  writing; unique-key conflicts only surface on the real write.
- The tool descriptions and server instructions tell the model to show the user the dry-run
  results and to call again with `dry_run=false` only after the user confirms.

## Authorization

1. Without a valid token, the server answers 401 with
   `WWW-Authenticate: Bearer resource_metadata="<origin>/.well-known/oauth-protected-resource<path>", scope="<SCOPE>"`.
2. The protected resource metadata names `RESOURCE_URL` as `resource`, the issuer as the only
   authorization server, and `SCOPE` as `scopes_supported`.
3. A token is accepted when its signature matches the JWKS and it carries `exp`, `sub`,
   `iss == ISSUER_URL` and an `aud` containing `RESOURCE_URL`, a trailing slash aside. A token
   lacking `SCOPE` gets 403 `insufficient_scope`. An unknown `kid` refetches the JWKS at most
   once a minute.
4. Before each upstream call, the token is exchanged at the realm's token endpoint, as
   `CLIENT_ID`, for a token with audience `AUDIENCE`. The result is cached under the token's
   sha256 until 30 seconds before either token expires.

### Headless clients

Clients without an interactive OAuth flow can use a Claude Code `headersHelper`.

Bootstrap once through the device flow, on a public client that may request `offline_access`:

```sh
#!/bin/sh
# usage: bootstrap.sh <product>
set -eu
realm=https://auth.example.com/realms/trustiant
client=trustiant-mcp-public
mkdir -p ~/.config/trustiant
verifier=$(openssl rand -hex 32)
challenge=$(printf %s "$verifier" | openssl dgst -sha256 -binary | openssl base64 | tr '+/' '-_' | tr -d '=\n')
device=$(curl -sS "$realm/protocol/openid-connect/auth/device" -d client_id=$client \
  --data-urlencode "scope=mcp:$1 offline_access" -d code_challenge="$challenge" -d code_challenge_method=S256 \
  | jq -e 'if .error then error(.error_description // .error) else . end')
echo "Open $(echo "$device" | jq -r .verification_uri_complete), then press Enter"
read -r _
next=$(mktemp ~/.config/trustiant/"$1".token.XXXXXX)
curl -sS "$realm/protocol/openid-connect/token" -d client_id=$client \
  -d grant_type=urn:ietf:params:oauth:grant-type:device_code \
  -d device_code="$(echo "$device" | jq -r .device_code)" -d code_verifier="$verifier" \
  | jq -e 'if .error then error(.error_description // .error) else . end | {refresh_token, access_token, expires_at: (now + .expires_in)}' > "$next"
mv "$next" ~/.config/trustiant/"$1".token
```

Then print fresh headers on every connect. The helper refreshes under a lock and writes the
rotated refresh token back through a 0600 temporary file:

```sh
#!/bin/sh
# usage: headers.sh <product>
set -eu
realm=https://auth.example.com/realms/trustiant
file="$HOME/.config/trustiant/$1.token"
exec 9>"$file.lock"
flock 9
if ! jq -e '.expires_at > now + 30' "$file" > /dev/null; then
  next=$(mktemp "$file.XXXXXX")
  jq -j .refresh_token "$file" | curl -sS "$realm/protocol/openid-connect/token" -d client_id=trustiant-mcp-public \
    -d grant_type=refresh_token --data-urlencode refresh_token@- \
    | jq -e 'if .error then error(.error_description // .error) else . end | {refresh_token, access_token, expires_at: (now + .expires_in)}' > "$next"
  mv "$next" "$file"
fi
jq -c '{Authorization: ("Bearer " + .access_token)}' "$file"
```

```json
{"mcpServers": {"trustrisk": {"type": "http", "url": "https://mcp.example.com/trustrisk/mcp",
  "headersHelper": "/path/headers.sh trustrisk"}}}
```

## Development

```sh
uv sync --package restmcp
uv run --package restmcp pytest restmcp/tests
uv run --package restmcp mypy --strict restmcp/src
```
