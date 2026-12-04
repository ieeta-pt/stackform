from collections.abc import Iterable
from dataclasses import dataclass, field

from ...ir import IRMcp


def compose_environment(defaults: dict[str, str], required: Iterable[str] = ()) -> tuple[str, ...]:
    """Compose ``environment`` entries: defaults the deploy environment may override, then required passthroughs."""
    return (
        *(f"{name}=${{{name}:-{value}}}" for name, value in defaults.items()),
        *(f"{name}=${{{name}}}" for name in required),
    )


@dataclass(frozen=True)
class DeployDatastore:
    service: str
    type: str
    image: str
    local: bool
    app_env: dict[str, str]
    service_env: dict[str, str]
    volume: str | None
    volume_path: str | None
    command: str | None = None


@dataclass(frozen=True)
class DeployVolume:
    name: str
    path: str


@dataclass(frozen=True)
class DeployMcp:
    """The spec's MCP server as a compose service, its settings defaulting to the ``mcp`` block."""

    server: IRMcp
    api_url: str

    def _env(self, setting: str) -> str:
        return f"{self.server.env_prefix}{setting}"

    @property
    def published_port(self) -> str:
        return f"${{{self._env('PORT')}:-{self.server.port}}}"

    @property
    def client_secret(self) -> str:
        return self._env("CLIENT_SECRET")

    @property
    def env_vars(self) -> dict[str, str]:
        return {self._env("ISSUER_URL"): "", self.client_secret: ""}

    @property
    def environment(self) -> tuple[str, ...]:
        defaults = {
            "API_URL": self.api_url,
            "RESOURCE_URL": self.server.resource,
            "CLIENT_ID": self.server.client,
            "AUDIENCE": self.server.audience,
            "SCOPE": self.server.scope,
            "PORT": str(self.server.port),
        }
        return (
            *compose_environment({self._env(setting): value for setting, value in defaults.items()}, self.env_vars),
            self._env("ALLOW_WRITES"),
        )


@dataclass(frozen=True)
class DeployContext:
    name: str
    port: int
    runtime: str
    application: str
    env_vars: dict[str, str]
    has_auth: bool
    has_frontend: bool
    host: str
    ssh_user: str
    ssh_key: str
    datastores: tuple[DeployDatastore, ...] = ()

    @property
    def local_datastores(self) -> tuple[DeployDatastore, ...]:
        return tuple(ds for ds in self.datastores if ds.local)

    @property
    def local_mongo(self) -> bool:
        return any(ds.type == "mongodb" for ds in self.local_datastores)


@dataclass(frozen=True)
class DockerDeployContext(DeployContext):
    image: str | None = None
    extra_services: tuple[tuple[str, dict], ...] = field(default_factory=tuple)
    include: tuple[str, ...] = field(default_factory=tuple)
    app_environment: tuple[str, ...] = field(default_factory=tuple)
    secret_env_names: tuple[str, ...] = field(default_factory=tuple)
    app_volumes: tuple[DeployVolume, ...] = field(default_factory=tuple)
    mcp: DeployMcp | None = None


@dataclass(frozen=True)
class SystemdDeployContext(DeployContext):
    user: str = "ubuntu"
    restart: str = "on-failure"