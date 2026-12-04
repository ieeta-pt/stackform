"""Runtime configuration shared by every product server; products subclass it to set an env prefix."""

from typing import Literal
from urllib.parse import urlsplit

from pydantic import AnyHttpUrl, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class McpSettings(BaseSettings):
    """Every field is read from ``<env_prefix><FIELD>``.

    Attributes:
        api_url: Base URL of the upstream REST API.
        resource_url: Canonical MCP URL: the PRM ``resource`` and the ``aud`` tokens must carry.
        issuer_url: Keycloak realm URL, checked against ``iss``.
        keycloak_url: Optional backchannel base for the JWKS and token endpoints.
        client_id: Confidential client that performs the token exchange.
        client_secret: Secret of ``client_id``.
        audience: Audience requested for upstream tokens.
        scope: Scope advertised in the PRM and required on incoming tokens.
        allow_writes: Registers bulk write tools.
    """

    model_config = SettingsConfigDict(extra="ignore")

    api_url: AnyHttpUrl
    resource_url: AnyHttpUrl
    issuer_url: AnyHttpUrl
    keycloak_url: AnyHttpUrl | None = None
    client_id: str
    client_secret: SecretStr
    audience: str
    scope: str
    host: str = "0.0.0.0"
    port: int = 8000
    timeout: float = 30.0
    allow_writes: bool = False
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"

    @property
    def realm_url(self) -> str:
        """The issuer, reached through ``keycloak_url`` when one is set."""
        issuer = str(self.issuer_url).rstrip("/")
        if self.keycloak_url is None:
            return issuer
        return str(self.keycloak_url).rstrip("/") + urlsplit(issuer).path

    @property
    def jwks_url(self) -> str:
        return f"{self.realm_url}/protocol/openid-connect/certs"

    @property
    def token_url(self) -> str:
        return f"{self.realm_url}/protocol/openid-connect/token"
