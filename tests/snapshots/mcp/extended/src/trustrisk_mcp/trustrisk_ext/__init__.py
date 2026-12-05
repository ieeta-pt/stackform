from typing import Any

from restmcp import Resource, RestClient, Tool


async def risk_matrix(client: RestClient, orgId: str) -> dict[str, Any]:
    return await client.get(f"/orgs/{orgId}/risk-matrix")


RESOURCES = (Resource("methodologies", "Risk methodologies the caller can read.", path="/methodologies"),)
TOOLS = (Tool("risk_matrix", "The organization's risk matrix.", risk_matrix),)
