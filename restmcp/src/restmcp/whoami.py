"""The ``whoami`` tool: the caller's identity as the verified token states it."""

from typing import Any

from typing_extensions import TypedDict

from restmcp.auth.verifier import verified_token
from restmcp.product import Tool


class Identity(TypedDict):
    sub: str | None
    email: str | None
    organization: Any
    roles: list[str]
    scopes: list[str]


async def whoami() -> Identity:
    token = verified_token()
    claims = token.claims or {}
    return Identity(
        sub=token.subject,
        email=claims.get("email"),
        organization=claims.get("organization"),
        roles=claims.get("realm_access", {}).get("roles", []),
        scopes=token.scopes,
    )


WHOAMI = Tool(
    "whoami",
    "Who the caller is: subject, email, organization, realm roles and granted scopes, read from "
    "the verified token without calling the API. Use it to confirm the connection works.",
    whoami,
)
