from dataclasses import dataclass, field

from ...ir import IRMcp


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
    """The spec's MCP server as a compose service reading its own env file, apart from the backend's."""

    server: IRMcp

    def _env(self, setting: str) -> str:
        return f"{self.server.env_prefix}{setting}"

    @property
    def _defaults(self) -> dict[str, str | None]:
        """Settings a deployment may override, with the values the bundle defaults them to, if any."""
        defaults = {
            "API_URL": self.server.api,
            "RESOURCE_URL": self.server.resource,
            "ISSUER_URL": self.server.issuer,
            "CLIENT_ID": self.server.client,
            "AUDIENCE": self.server.audience,
            "SCOPE": self.server.scope,
            "ALLOW_WRITES": "false",
        }
        return {self._env(setting): value for setting, value in defaults.items()}

    @property
    def settings(self) -> dict[str, str]:
        return {name: value for name, value in self._defaults.items() if value is not None}

    @property
    def required(self) -> tuple[str, ...]:
        """Settings without a default, which the deployment must set."""
        return tuple(name for name, value in self._defaults.items() if value is None)

    @property
    def client_secret(self) -> str:
        """Issued by the identity provider, so the bundle never generates it."""
        return self._env("CLIENT_SECRET")

    @property
    def unset(self) -> tuple[str, ...]:
        """Settings left empty in the example env file."""
        return (*self.required, self.client_secret)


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