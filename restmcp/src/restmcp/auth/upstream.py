"""Authorization sent to the upstream API on behalf of the MCP caller."""

from restmcp.auth.exchange import TokenExchanger
from restmcp.auth.verifier import verified_token


async def upstream_authorization(exchanger: TokenExchanger) -> str:
    """``Bearer`` header carrying the caller's exchanged token, never the token the caller sent."""
    return f"Bearer {await exchanger.exchange(verified_token())}"
