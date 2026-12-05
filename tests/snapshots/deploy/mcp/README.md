# trustrisk Deployment

This directory contains Docker deployment configuration for trustrisk.

## Prerequisites

- Docker and Docker Compose installed
- Git (for cloning the repository)

## Quick Start

### 1. Configure Environment Variables

Edit the `.env` file with your configuration:

```bash
MONGO_URI=mongodb://mongodb:27017
MONGO_DB=trustrisk
```

The `mcp` service reads `mcp.env` instead, never `.env`. Copy `mcp.env.example`
to `mcp.env`, then set `TRUSTRISK_MCP_ISSUER_URL` and `TRUSTRISK_MCP_CLIENT_SECRET`.

### 2. Start Services

```bash
docker compose up -d
```

This will start:
- Backend API on port 8000
- MCP server on port 8002
- mongodb on internal network (not exposed externally)

### 3. Check Status

```bash
docker compose ps
docker compose logs -f
```

## Services

- **app**: Backend API service
  - ASGI application: `app:app`
  - Port: 8000
  - Built from: `backend/`


- **mcp**: MCP server reading the API with each caller's exchanged token
  - Port: 8002, published on `${MCP_PORT:-8002}`
  - Built from: `mcp/`, locked once with `uv lock --project mcp`
  - API: `http://app:8000/api/v1`
  - Settings: `mcp.env`; the playbook renders it from inventory variables of the same names, falling back to the defaults in `mcp.env.example`
  - Issuer URL: the playbook fails unless the inventory sets `TRUSTRISK_MCP_ISSUER_URL`
  - Client secret: the playbook fails unless `.secrets/TRUSTRISK_MCP_CLIENT_SECRET` holds the identity provider's secret
  - Bulk writes: off until `TRUSTRISK_MCP_ALLOW_WRITES=true`

- **mongodb**: mongodb database (`mongo:8`)
  - Data volume: `mongodb_data`

## Development

To rebuild after code changes:

```bash
docker compose build
docker compose up -d
```

## Production Deployment

Install the Ansible collections once:

```bash
ansible-galaxy collection install -r requirements.yml
```

Set the server in `inventory.yml` and the environment values under `app_env` in
`group_vars/default.yml`, then deploy:

```bash
ansible-playbook playbook.yml
```

The release runs from `/opt/<project>`. Secrets the backend generates are created on the
first release and reused afterwards. A failed release restores the previous image tag;
images older than the last 3 releases are pruned.

## Hardening: encrypt secrets at rest with ansible-vault

By default, secrets are generated during the build and written to the local
`.env` file in plaintext, and `docker-compose.yml` reads them as `${VAR}`. This
is convenient but leaves secrets unencrypted on the control node and unsafe to
commit. When you need secrets encrypted at rest in source control, `ansible-vault`
is the opt-in upgrade path.

1. Move the sensitive entries from `.env` into `group_vars/all/secrets.yml`
   (Ansible auto-loads this file for every host):

   ```yaml
   ```

2. Encrypt the file so it is safe to commit:

   ```bash
   ansible-vault encrypt group_vars/all/secrets.yml
   ```

3. Supply the vault password when running the playbook:

   ```bash
   ansible-playbook -i inventory.yml playbook.yml --ask-vault-pass
   # unattended runs can read the password from a file instead:
   ansible-playbook -i inventory.yml playbook.yml --vault-password-file .vault-pass
   ```

Deploy-time generation remains the default; enable vault only when you need
secrets encrypted at rest.

## Stopping Services

```bash
docker compose down
```

To also remove volumes:

```bash
docker compose down -v
```

## Troubleshooting

### Backend won't start

Check logs:
```bash
docker compose logs app
```

Common issues:
- mongodb not ready: Wait a few seconds and restart
- Missing environment variables: Check `.env` file
- Port already in use: Change port in docker-compose.yml


### Database connection errors

- mongodb should be running: `docker compose ps mongodb`
