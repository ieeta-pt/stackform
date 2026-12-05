from pydantic import AnyHttpUrl
from restmcp import McpSettings


class Settings(McpSettings, env_prefix='TRUSTRISK_MCP_', validate_default=True):
    resource_url: AnyHttpUrl = 'https://mcp.trustiant.example/trustrisk/mcp'
    client_id: str = 'trustrisk-mcp'
    audience: str = 'trustrisk'
    scope: str = 'mcp:trustrisk'
    port: int = 8002
