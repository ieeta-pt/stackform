import pytest

from restmcp import McpSettings


def test_endpoints_follow_the_issuer(settings: McpSettings) -> None:
    assert settings.jwks_url == f"{settings.issuer_url}/protocol/openid-connect/certs"
    assert settings.token_url == f"{settings.issuer_url}/protocol/openid-connect/token"


def test_backchannel_replaces_the_issuer_origin(settings: McpSettings) -> None:
    internal = settings.model_copy(update={"keycloak_url": "http://keycloak:8080"})
    assert internal.token_url == "http://keycloak:8080/realms/test/protocol/openid-connect/token"


def test_fields_come_from_the_prefixed_environment(monkeypatch: pytest.MonkeyPatch, settings: McpSettings) -> None:
    class ProductSettings(McpSettings, env_prefix="PRODUCT_MCP_"):
        pass

    for field, value in settings.model_dump(mode="json", exclude_none=True).items():
        monkeypatch.setenv(f"PRODUCT_MCP_{field.upper()}", str(value))
    monkeypatch.setenv("PRODUCT_MCP_CLIENT_SECRET", "s3")
    monkeypatch.setenv("PRODUCT_MCP_ALLOW_WRITES", "true")
    loaded = ProductSettings()
    assert loaded.allow_writes is True
    assert loaded.client_secret.get_secret_value() == "s3"
