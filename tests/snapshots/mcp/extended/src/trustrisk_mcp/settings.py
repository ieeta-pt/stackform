from pydantic import AnyHttpUrl
from restmcp import McpSettings


class Settings(McpSettings, env_prefix='TRUSTRISK_MCP_', validate_default=True):
    api_url: AnyHttpUrl = 'http://app:8000/api/v1'
    resource_url: AnyHttpUrl = 'https://mcp.trustiant.example/trustrisk/mcp'
    issuer_url: AnyHttpUrl = 'https://auth.trustiant.example/realms/trustiant'
    client_id: str = 'trustrisk-mcp'
    audience: str = 'trustrisk'
    scope: str = 'mcp:trustrisk'
    port: int = 8002
