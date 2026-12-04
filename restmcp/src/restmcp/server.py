"""Assembly of a stateless streamable-HTTP MCP resource server from a product."""

from functools import partial
from typing import Any
from urllib.parse import urlsplit

import httpx
from jwt import PyJWKClient
from mcp.server.auth.settings import AuthSettings
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from starlette.applications import Starlette

from restmcp.auth import (
    JwksTokenVerifier,
    ScopeChallengeMiddleware,
    TokenExchanger,
    upstream_authorization,
)
from restmcp.client import RestClient
from restmcp.product import Product
from restmcp.settings import McpSettings
from restmcp.toolset import DRY_RUN_PROTOCOL, ResourceToolset, bind
from restmcp.whoami import WHOAMI

RESTRICTED_NOTE = (
    " A result with restricted=true means the caller's role may not see that data; "
    "never report it as an empty list."
)
WRITE_NOTE = f" bulk_* tools change data. {DRY_RUN_PROTOCOL}"


class ResourceServer(FastMCP[Any]):
    """FastMCP whose bearer challenges also name the scope clients must request."""

    def __init__(self, name: str, required_scope: str, **settings: Any) -> None:
        super().__init__(name, **settings)
        self.required_scope = required_scope

    def streamable_http_app(self) -> Starlette:
        app = super().streamable_http_app()
        app.add_middleware(ScopeChallengeMiddleware, required_scope=self.required_scope)
        return app


def build_server(
    product: Product, settings: McpSettings, transport: httpx.AsyncBaseTransport | None = None
) -> FastMCP[Any]:
    """Create the server for ``product``: it accepts only tokens issued for ``settings.resource_url``
    and calls the API with each caller's exchanged token.

    ``transport`` carries both the API and the token-exchange requests, so tests can mock both.
    """
    exchanger = TokenExchanger(
        settings.token_url,
        settings.client_id,
        settings.client_secret,
        settings.audience,
        settings.timeout,
        transport,
    )
    client = RestClient(
        str(settings.api_url), partial(upstream_authorization, exchanger), settings.timeout, transport
    )
    resource = urlsplit(str(settings.resource_url))
    writes = settings.allow_writes and any(r.writes for r in product.resources)
    server = ResourceServer(
        product.name,
        settings.scope,
        instructions=product.instructions + RESTRICTED_NOTE + (WRITE_NOTE if writes else ""),
        host=settings.host,
        port=settings.port,
        log_level=settings.log_level,
        streamable_http_path=resource.path,
        stateless_http=True,
        json_response=True,
        token_verifier=JwksTokenVerifier(
            PyJWKClient(settings.jwks_url), str(settings.issuer_url), str(settings.resource_url)
        ),
        auth=AuthSettings(
            issuer_url=settings.issuer_url,
            resource_server_url=settings.resource_url,
            required_scopes=[settings.scope],
            validate_token_resource=True,
        ),
        transport_security=TransportSecuritySettings(
            allowed_hosts=[resource.netloc, "127.0.0.1:*", "localhost:*"],
            allowed_origins=[f"{resource.scheme}://{resource.netloc}"],
        ),
    )
    toolset = ResourceToolset(client, product.resources, settings.allow_writes)
    for spec in (*toolset.tools(), *(bind(tool, client) for tool in (*product.tools, WHOAMI))):
        server.add_tool(
            spec.fn,
            name=spec.name,
            description=spec.description,
            annotations=spec.annotations,
            structured_output=True,
        )
    return server


def serve(product: Product, settings_cls: type[McpSettings] = McpSettings) -> None:
    """Serve ``product`` over streamable HTTP with settings read from the environment."""
    settings = settings_cls()  # type: ignore[call-arg]  # fields come from the environment
    build_server(product, settings).run("streamable-http")
