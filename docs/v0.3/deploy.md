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
cd target
cp mcp.env.example mcp.env   # then set the client secret
docker compose up -d
```

`all` writes `backend/`, `mcp/` and the bundle into the same directory, which
the compose file expects. The MCP image installs exactly what `uv.lock` pins,
so lock `mcp/` once and keep the lockfile, as described in the
[build target](mcp.md#build-target).

## The `mcp` service

For an `mcp` block named `register` on `port: 8001`:

```yaml
mcp:
  build: ./mcp
  env_file:
    - mcp.env
  ports:
    - "${MCP_PORT:-8001}:8001"
  depends_on:
    - app
  restart: unless-stopped
```

The service reads its settings from `mcp.env` alone, and `app` keeps reading
`.env`: neither service receives the other's secrets. `MCP_PORT` moves the
published port, as `APP_PORT` does for `app`.

## `mcp.env`

Behind an API on `deploy.port: 8000` with prefix `/api/v1`, for an `mcp`
block declaring `issuer` but no `api`, the bundle's `mcp.env.example` reads:

```sh
REGISTER_MCP_API_URL=http://app:8000/api/v1
REGISTER_MCP_RESOURCE_URL=https://register.example.com/mcp
REGISTER_MCP_ISSUER_URL=https://auth.example.com/realms/register
REGISTER_MCP_CLIENT_ID=register-mcp
REGISTER_MCP_AUDIENCE=register
REGISTER_MCP_SCOPE=mcp:register
REGISTER_MCP_ALLOW_WRITES=false
REGISTER_MCP_CLIENT_SECRET=
```

| Variable | Value in the bundle |
| --- | --- |
| `API_URL` | The `mcp` block's `api`, else the `app` service, `http://app:<deploy.port><api prefix>` |
| `ISSUER_URL` | The `mcp` block's `issuer`, else none: the deployment sets it |
| `RESOURCE_URL`, `CLIENT_ID`, `AUDIENCE`, `SCOPE` | Defaults from the `mcp` block |
| `ALLOW_WRITES` | `false`, so bulk tools stay off |
| `CLIENT_SECRET` | None: the identity provider issues it |

Every variable carries the `<NAME>_MCP_` prefix of the generated settings, and
any other `McpSettings` field, such as `<NAME>_MCP_LOG_LEVEL`, can be added.
The container port stays the `mcp` block's `port`.

## Ansible

The playbook renders the remote `mcp.env` from `roles/app/templates/mcp.env.j2`,
where each setting is an Ansible variable of the same name. The table's
defaults apply when a variable is unset, so per-environment values go in the
inventory or `group_vars`. A staging inventory that requests tokens for another
audience and allows bulk writes sets:

```yaml
REGISTER_MCP_ISSUER_URL: https://idp.example.com/realms/staging
REGISTER_MCP_AUDIENCE: register-staging
REGISTER_MCP_ALLOW_WRITES: true
```

Without `issuer` in the `mcp` block, the playbook fails when
`REGISTER_MCP_ISSUER_URL` is unset. It reads the client
secret from `.secrets/REGISTER_MCP_CLIENT_SECRET` and fails when that file is
missing: unlike the backend's secrets, which the playbook generates, this one
comes from the identity provider.

`ALLOW_WRITES` only has an effect when the spec sets `writes: true`; otherwise
the server has no bulk tools to register.
