---
title: Deploy bundle
description: How the Docker deploy bundle runs the spec's MCP server as an mcp compose service next to the backend, which settings it passes, and how a deployment overrides them.
---

The [`deploy:`](../v0.2/Reference/configuration/deploy.md) section works as in
v0.2. With `runtime: docker`, a spec that also declares a root
[`mcp`](mcp.md) block gets one more compose service, `mcp`, so the bundle runs
the MCP server next to the backend without a hand-written service. A spec
without `mcp` gets the same bundle as before.

```sh
stackform build api.yaml all -o ./target
uv lock --project target/mcp
cd target && docker compose up -d
```

`all` writes `backend/`, `mcp/` and the bundle into the same directory, which
the compose file expects. The MCP image installs exactly what `uv.lock` pins,
so lock `mcp/` once and keep the lockfile, as described in the
[build target](mcp.md#build-target).

## The `mcp` service

For an `mcp` block named `register` on `port: 8001`, behind an API on
`deploy.port: 8000` with prefix `/api/v1`:

```yaml
mcp:
  build: ./mcp
  environment:
    - REGISTER_MCP_API_URL=${REGISTER_MCP_API_URL:-http://app:8000/api/v1}
    - REGISTER_MCP_RESOURCE_URL=${REGISTER_MCP_RESOURCE_URL:-https://register.example.com/mcp}
    - REGISTER_MCP_CLIENT_ID=${REGISTER_MCP_CLIENT_ID:-register-mcp}
    - REGISTER_MCP_AUDIENCE=${REGISTER_MCP_AUDIENCE:-register}
    - REGISTER_MCP_SCOPE=${REGISTER_MCP_SCOPE:-mcp:register}
    - REGISTER_MCP_PORT=${REGISTER_MCP_PORT:-8001}
    - REGISTER_MCP_ISSUER_URL=${REGISTER_MCP_ISSUER_URL}
    - REGISTER_MCP_CLIENT_SECRET=${REGISTER_MCP_CLIENT_SECRET}
    - REGISTER_MCP_ALLOW_WRITES
  ports:
    - "${REGISTER_MCP_PORT:-8001}:${REGISTER_MCP_PORT:-8001}"
  depends_on:
    - app
  restart: unless-stopped
```

| Variable | Value in the bundle |
| --- | --- |
| `API_URL` | The `app` service, `http://app:<deploy.port><api prefix>` |
| `RESOURCE_URL`, `CLIENT_ID`, `AUDIENCE`, `SCOPE`, `PORT` | Defaults from the `mcp` block |
| `ISSUER_URL` | No default: set it in `.env` |
| `CLIENT_SECRET` | A deploy secret: never written to the bundle |
| `ALLOW_WRITES` | Unset unless the environment sets it, so bulk tools stay off |

Every variable carries the `<NAME>_MCP_` prefix of the generated settings. The
service receives only these variables: unlike `app`, it does not read `.env`
as an `env_file`, so the backend's secrets never reach it.

## Secrets

`<NAME>_MCP_ISSUER_URL` and `<NAME>_MCP_CLIENT_SECRET` join `.env.example`
with empty values. The client secret is a deploy secret like the backend's:
compose passes it through as `${...}` with no default, and the Ansible role
writes it to the remote `.env` from `.secrets/<NAME>_MCP_CLIENT_SECRET`. The
identity provider issues that secret, so put it in that file before the
playbook runs; when the file is missing, Ansible generates a random value the
token exchange will reject.

## Per-environment overrides

Each default is `${VAR:-default}`, so the deployment environment decides:
a variable set in the shell or in the bundle's `.env` replaces the spec's
value, and an empty or missing one keeps it. A staging host that requests
tokens for another audience and allows bulk writes sets:

```sh
REGISTER_MCP_AUDIENCE=register-staging
REGISTER_MCP_ALLOW_WRITES=true
```

`ALLOW_WRITES` only has an effect when the spec sets `writes: true`; otherwise
the server has no bulk tools to register.
