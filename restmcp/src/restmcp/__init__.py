"""MCP resource server that turns a table of REST resources into tools."""

from restmcp.auth import (
    JwksTokenVerifier,
    ThrottledJwksClient,
    TokenExchanger,
    upstream_authorization,
)
from restmcp.client import RestClient
from restmcp.errors import ExchangeError, RestMcpError, RestrictedError, UpstreamError
from restmcp.product import Product, Tool
from restmcp.resource import BulkOp, Choice, Paging, Resource, format_path
from restmcp.server import build_server, serve
from restmcp.settings import McpSettings
from restmcp.toolset import DRY_RUN_PROTOCOL, ResourceToolset

__all__ = [
    "DRY_RUN_PROTOCOL",
    "BulkOp",
    "Choice",
    "ExchangeError",
    "JwksTokenVerifier",
    "McpSettings",
    "Paging",
    "Product",
    "Resource",
    "ResourceToolset",
    "RestClient",
    "RestMcpError",
    "RestrictedError",
    "ThrottledJwksClient",
    "TokenExchanger",
    "Tool",
    "UpstreamError",
    "build_server",
    "format_path",
    "serve",
    "upstream_authorization",
]
