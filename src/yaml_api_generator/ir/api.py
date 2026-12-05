"""Intermediate Representation (IR) for API specification.

Defines the complete IR structure representing a validated YAML API spec.
All IR types are frozen dataclasses for immutability and type safety.

Key structures:
- IRApi: Top-level API metadata (base path, version, CORS)
- IRCollection: Entity collection with fields and operations
- IRRoute: HTTP endpoint with authorization rules
- IRDocument: Complete parsed specification
- IRIdentityCollection: Authentication collection configuration
- IRProvider: OIDC/SAML authentication provider settings

Authorization:
- IRAccessRule: Role and condition-based access control
- WhenExpr: Authorization expression AST (imported from ir.when)

The IR serves as the single source of truth for code generation,
eliminating repeated YAML parsing and validation.
"""

import re
from collections.abc import Collection, Iterable, Mapping
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, ClassVar
from urllib.parse import urlparse

from .when import WhenExpr
from ..constants import CRUD_OPERATIONS
from ..runtime.lifecycle import Lifecycle
from ..utils.strings import to_pascal_case

_PATH_PARAM = re.compile(r"\{(\w+)\}")


@dataclass(frozen=True)
class IROIDCProvider:
    name: str
    client_id: str
    type: str = "oidc"
    trust: str = "app"
    client_secret: str | None = None
    discovery_url: str | None = None
    issuer: str | None = None
    audiences: tuple[str, ...] = ()
    pkce: bool = False
    dpop: bool = False

    @property
    def is_idp(self) -> bool:
        return self.trust == "idp"


@dataclass(frozen=True)
class IRSAMLProvider:
    name: str
    type: str = "saml"
    idp_metadata_url: str | None = None
    sp_entity_id: str | None = None
    is_idp: ClassVar[bool] = False


IRProvider = IROIDCProvider | IRSAMLProvider


@dataclass(frozen=True)
class IRDeployDocker:
    image: str | None = None
    registry: str | None = None
    delivery: str = "registry"
    retain: int = 3
    memory_limits: dict[str, str] = field(default_factory=dict)
    mongo_cache_gb: float | None = None


@dataclass(frozen=True)
class IRDeploySystemd:
    user: str = "ubuntu"
    restart: str = "on-failure"


@dataclass(frozen=True)
class IRDeployProcess:
    """One long-running backend process; ``asgi`` serves HTTP, ``command`` runs anything else."""

    name: str
    asgi: str | None = None
    command: str | tuple[str, ...] | None = None
    env: dict[str, str] = field(default_factory=dict)
    depends_on: dict[str, str] = field(default_factory=dict)


GENERATED_ASGI_PROCESS = IRDeployProcess(name="app", asgi="app:app")
FRONTEND_SERVICE = "frontend"


@dataclass(frozen=True)
class IRDeployBackend:
    packages: tuple[str, ...] = ()
    system_packages: tuple[str, ...] = ()
    processes: tuple[IRDeployProcess, ...] = (GENERATED_ASGI_PROCESS,)


@dataclass(frozen=True)
class IRDeployFrontend:
    """A hand-written frontend; ``env`` names are served at runtime through ``/config.js``."""

    source: str | None = None
    build: str = "npm run build"
    output: str = "dist"
    env: tuple[str, ...] = ()
    args: tuple[str, ...] = ()
    secrets: tuple[str, ...] = ()


@dataclass(frozen=True)
class IRDeployEnvironment:
    name: str
    env: dict[str, str] = field(default_factory=dict)
    secrets: tuple[str, ...] = ()


@dataclass(frozen=True)
class IRDeploy:
    runtime: str
    name: str | None = None
    port: int = 8000
    mongo_local: bool | None = None
    """Explicit ``deploy.mongo.local``; when unset each MongoDB datastore is local if its URI is."""
    env_vars: tuple[str, ...] = field(default_factory=tuple)
    docker: IRDeployDocker | None = None
    systemd: IRDeploySystemd | None = None
    extra_services: tuple[tuple[str, dict], ...] = field(default_factory=tuple)
    include: tuple[str, ...] = field(default_factory=tuple)
    backend: IRDeployBackend = field(default_factory=IRDeployBackend)
    frontend: IRDeployFrontend = field(default_factory=IRDeployFrontend)
    environments: tuple[IRDeployEnvironment, ...] = ()


@dataclass(frozen=True)
class IRSortKey:
    field: str
    dir: str = "asc"


@dataclass(frozen=True)
class IRPageSize:
    default: int
    max: int


@dataclass(frozen=True)
class IRPagination:
    strategy: str
    size: IRPageSize
    count: str = "none"
    on_overflow: str = "clamp"
    envelope: bool = False
    sort: tuple[IRSortKey, ...] = ()


@dataclass(frozen=True)
class IROperation:
    name: str
    query: dict | None = None
    handler: str | None = None

    _LISTING_COMMANDS: ClassVar[frozenset[str]] = frozenset({"find", "aggregate"})

    @property
    def lists(self) -> bool:
        """Whether the operation runs a query answering with every row it matches."""
        return self.handler is None and (self.query or {}).get("command") in self._LISTING_COMMANDS


@dataclass(frozen=True)
class IRRepository:
    name: str
    entity: str | None = None
    crud: tuple[str, ...] = CRUD_OPERATIONS
    operations: dict[str, IROperation] = field(default_factory=dict)
    datastore: str | None = None
    abstract: bool = False
    inherits: str | None = None
    files: str | None = None


@dataclass(frozen=True)
class IROperations:
    list: bool
    get: bool
    create: bool
    update: bool
    replace: bool
    delete: bool


@dataclass(frozen=True)
class IRCors:
    origins: list[str] = field(default_factory=lambda: ["*"])
    methods: list[str] = field(default_factory=lambda: ["*"])
    headers: list[str] = field(default_factory=lambda: ["*"])
    credentials: bool = False


DEFAULT_FILE_MAX_SIZE = 10 * 1024 ** 2
DEFAULT_MAX_FILES = 10
DEFAULT_BULK_MAX = 200


@dataclass(frozen=True)
class IRFileLimits:
    max_size: int = DEFAULT_FILE_MAX_SIZE
    # Lowercased MIME patterns; "image/*" wildcards; () accepts any type.
    types: tuple[str, ...] = ()


@dataclass(frozen=True)
class IRApi:
    basePath: str
    version: str | None
    cors: IRCors | None = None
    port: int = 8000
    files: IRFileLimits | None = None
    max_files: int | None = None
    security_headers: bool = True

    @property
    def prefix(self) -> str:
        """The path every route of the API starts with."""
        return f"{self.basePath}/{self.version}" if self.version else self.basePath


@dataclass(frozen=True)
class IRSession:
    algorithm: str = "HS256"
    ttl: int | None = None
    refresh: bool = False
    delivery: str = "token-url"

    REFRESHED_ACCESS_TTL: ClassVar[int] = 900

    @property
    def uses_asymmetric(self) -> bool:
        return self.algorithm == "RS256"

    @property
    def access_ttl(self) -> int | None:
        """Access-token lifetime in seconds; None leaves it to JWT_EXPIRATION_HOURS."""
        return self.ttl or (self.REFRESHED_ACCESS_TTL if self.refresh else None)


@dataclass(frozen=True)
class IRMongo:
    uri: str = "mongodb://localhost:27017"
    database: str = "yaml_api"
    type: str = "mongodb"

    @property
    def is_local(self) -> bool:
        """Whether the URI points at a server on the deploy host itself."""
        return any(host in self.uri for host in ("localhost", "127.0.0.1"))


@dataclass(frozen=True)
class IRPostgres:
    dsn: str = "postgresql+asyncpg://localhost:5432/yaml_api"
    type: str = "postgres"


IRMongoDatastore = IRMongo
IRPostgresDatastore = IRPostgres
IRDatastore = IRMongo | IRPostgres


@dataclass(frozen=True)
class IRFilesystemStore:
    path: str
    limits: IRFileLimits | None = None
    type: str = "filesystem"


_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1"})


@dataclass(frozen=True)
class IRS3Store:
    bucket: str
    endpoint: str | None = None
    region: str | None = None
    access_key: str | None = None
    secret_key: str | None = None
    prefix: str = ""
    limits: IRFileLimits | None = None
    type: str = "s3"

    @property
    def local(self) -> bool:
        """A local endpoint is a development MinIO whose bucket the app may create."""
        return urlparse(self.endpoint or "").hostname in _LOCAL_HOSTS


IRFileStore = IRFilesystemStore | IRS3Store


@dataclass(frozen=True)
class IRFileField:
    name: str
    store: str
    limits: IRFileLimits
    required: bool = False
    readonly: bool = False
    multiple: bool = False
    max_items: int | None = None
    disposition: str = "attachment"


@dataclass(frozen=True)
class IRCollection:
    name: str
    entity_name: str
    type: str
    idField: str
    idFormat: str
    fields: dict[str, Any]
    datastore: str | None = None
    files: dict[str, IRFileField] = field(default_factory=dict)
    file_store: str | None = None
    lifecycle: Lifecycle = Lifecycle()

    def scope(self, params: Iterable[str], record_param: str | None) -> tuple[str, ...]:
        """The path parameters, besides the record's own, that name fields of this collection."""
        return tuple(param for param in params if param != record_param and param in self.fields)


SECRET_FIELD: dict[str, Any] = {"type": "string", "required": True, "minLength": 1}
"""The config of a credential a request sends, such as a password."""


def payload_fields(
    fields: dict[str, Any], excluded: Collection[str] = ()
) -> dict[str, dict[str, Any]]:
    """The field configs a request payload is checked against: no ids, auth or ``excluded`` fields.

    Readonly fields stay, since their keys are rejected and their defaults filled in.
    """
    return {
        name: config
        for name, config in fields.items()
        if isinstance(config, dict)
        and config.get("type") != "id"
        and name != "_auth"
        and name not in excluded
    }


@dataclass(frozen=True)
class IRSymbolRef:
    root: str
    path: tuple[str, ...] = ()


@dataclass(frozen=True)
class IRLiteralRef:
    value: Any


WhereRhs = IRSymbolRef | IRLiteralRef


@dataclass(frozen=True)
class IRWhereConjunct:
    field: str
    rhs: WhereRhs


@dataclass(frozen=True)
class IRDocumentBinding:
    collection: str
    id_param: str | None = None
    where: tuple[IRWhereConjunct, ...] = ()


@dataclass(frozen=True)
class IRIdentityBinding:
    entity_name: str
    collection_name: str


@dataclass(frozen=True)
class IRRequestBinding:
    part: str | None = None
    type_name: str | None = None
    raw: bool = False


IRBinding = IRIdentityBinding | IRDocumentBinding | IRRequestBinding


@dataclass(frozen=True)
class IRPolicy:
    name: str
    when: WhenExpr
    given: dict[str, IRBinding] = field(default_factory=dict)
    params: tuple[str, ...] = ()


@dataclass(frozen=True)
class IRDto:
    name: str
    fields: dict[str, Any]


@dataclass(frozen=True)
class IRVendoredImport:
    alias: str
    package: str
    source: Path
    requires: tuple[str, ...] = ()


AUTHENTICATED = "*"
"""The principal of a rule that any authenticated caller satisfies."""


class CallerDemand:
    """What an access rule asks of the caller: ``principal`` names the identity collection
    (``identity:<collection>``), ``AUTHENTICATED`` or nothing; ``required_role`` a role it holds."""

    principal: str
    required_role: str | None
    effect: str

    @property
    def admits_anonymous(self) -> bool:
        """Whether the rule can hold for a caller who presents no credentials."""
        return not self.principal and self.required_role is None

    @staticmethod
    def anonymous_admitted(rules: "Iterable[CallerDemand] | None") -> bool:
        """Whether an allow rule among ``rules`` can admit a caller who presents no credentials."""
        return any(rule.effect == "allow" and rule.admits_anonymous for rule in rules or ())


@dataclass(frozen=True)
class IRAccessRule(CallerDemand):
    principal: str
    required_role: str | None = None
    identity_symbols: dict[str, IRIdentityBinding] = field(default_factory=dict)
    document_symbols: dict[str, IRDocumentBinding] = field(default_factory=dict)
    request_symbols: dict[str, IRRequestBinding] = field(default_factory=dict)
    when: WhenExpr | None = None
    effect: str = "allow"
    reason: str | None = None
    bind: dict[str, WhereRhs] = field(default_factory=dict)


@dataclass(frozen=True)
class IRServiceInput:
    fields: dict[str, Any] = field(default_factory=dict)

    @property
    def names(self) -> frozenset[str]:
        return frozenset(self.fields)


@dataclass(frozen=True)
class IRService:
    name: str
    repository: str | None = None
    operation: str | None = None
    handler: str | None = None
    inherits: str | None = None
    input: IRServiceInput | None = None
    forwarding: dict[str, WhereRhs] = field(default_factory=dict)


@dataclass(frozen=True)
class IRServiceBase:
    """An abstract service, generated as the base class of the services extending it.

    ``operations`` maps each operation the class implements to its handler, or
    to None when the service runs the repository operation of the same name.
    """

    name: str
    operations: dict[str, str | None] = field(default_factory=dict)
    inherits: str | None = None


@dataclass(frozen=True)
class IRRoute:
    method: str
    path: str
    operation: str
    collection: str | None = None   # DEPRECATED: Routes don't have collections. They'r independent concepts
    service: str | None = None
    is_public: bool = True
    access_rules: list[IRAccessRule] | None = None
    handler: str | None = None
    pagination: IRPagination | None = None
    # The path parameter carrying the id of the record the route acts on.
    record_param: str | None = None
    # Path parameters naming fields of the collection: the route reaches only rows holding their values.
    scope: tuple[str, ...] = ()
    # The controller declaring the route; None for a v0.1 collection route.
    controller: str | None = None

    @property
    def path_params(self) -> list[str]:
        return _PATH_PARAM.findall(self.path)

    @property
    def collection_path(self) -> str:
        """The path without a trailing record parameter."""
        return self.path.removesuffix(f"/{{{self.record_param}}}") if self.record_param else self.path

    @property
    def admits_anonymous(self) -> bool:
        """Whether an access rule of the route can admit a caller who presents no credentials."""
        return CallerDemand.anonymous_admitted(self.access_rules)

    @property
    def serves_crud(self) -> bool:
        """Whether a repository CRUD operation serves the route, fetching its own record."""
        return self.handler is None and self.collection is not None and self.operation in CRUD_OPERATIONS

    @property
    def precedence(self) -> tuple[bool, ...]:
        """Sort key under which a literal path segment outranks a parameter at the same position."""
        return tuple(segment.startswith("{") for segment in self.path.split("/"))

    def body_dto(self, dtos: dict[str, IRDto]) -> IRDto | None:
        """The DTO that the first DTO-typed request-body binding gives this route's body."""
        return next(
            (
                dtos[binding.type_name]
                for rule in self.access_rules or ()
                for binding in rule.request_symbols.values()
                if binding.part in (None, "body") and binding.type_name in dtos
            ),
            None,
        )


@dataclass(frozen=True)
class IRFileRoute:
    action: str
    method: str
    path: str
    collection: str
    field: str
    item: bool
    # The get route (download) or update route (replace/remove) whose access applies.
    source: IRRoute


@dataclass(frozen=True)
class IRBulkRoute:
    path: str
    # Patch keys an update may set; empty leaves the patch to the source route's validation.
    fields: tuple[str, ...]
    max: int
    # The create, update or delete route run once per item, whose access applies.
    source: IRRoute
    method: ClassVar[str] = "POST"

    @property
    def operation(self) -> str:
        return self.source.operation

    @property
    def envelope_name(self) -> str:
        return f"Bulk{self.operation.capitalize()}{to_pascal_case(self.source.collection)}"


@dataclass(frozen=True)
class IRMcpTool:
    controller: str
    # Snake-case stem of the tool names: list_<name>, get_<name>, bulk_<op>_<name>.
    name: str
    description: str
    list_route: IRRoute | None
    get_route: IRRoute | None
    # List routes of other controllers tried in order after the list route answers 403.
    fallbacks: tuple[IRRoute, ...] = ()
    # Fields stripped from every returned record.
    omit: frozenset[str] = frozenset()
    bulk: tuple[IRBulkRoute, ...] = ()


@dataclass(frozen=True)
class IRMcp:
    name: str
    resource: str
    scope: str
    client: str
    audience: str
    instructions: str = ""
    port: int = 8000
    # Compile-time ceiling for bulk tools; the runtime must also allow writes.
    writes: bool = False
    # Vendored package exporting extra resources and tools; it ships with the MCP server only.
    extend: IRVendoredImport | None = None
    tools: tuple[IRMcpTool, ...] = ()

    @property
    def vendored_imports(self) -> tuple[IRVendoredImport, ...]:
        return (self.extend,) if self.extend else ()

    @property
    def package(self) -> str:
        return f"{self.name}_mcp"

    @property
    def env_prefix(self) -> str:
        """Prefix of the environment variables overriding the server settings."""
        return f"{self.package.upper()}_"


@dataclass(frozen=True)
class IRRolesConfig:
    values: tuple[str, ...]
    default: str
    hierarchy: dict[str, tuple[str, ...]] = field(default_factory=dict)


class RoleHierarchyCycleError(ValueError):
    """Raised when a role hierarchy contains a cycle (or self-inclusion)."""

    def __init__(self, role: str) -> None:
        super().__init__(f"role hierarchy contains a cycle through '{role}'")
        self.role = role


def flatten_role_hierarchy(
    hierarchy: dict[str, Iterable[str]],
) -> dict[str, set[str]]:
    """Transitively expand role inclusions.

    Given {admin: [moderator], moderator: [user]},
    produces {admin: {moderator, user}, moderator: {user}}.

    Raises RoleHierarchyCycleError if the inclusions form a cycle.
    """
    flattened: dict[str, set[str]] = {}
    in_progress: set[str] = set()

    def _expand(role: str) -> set[str]:
        if role in flattened:
            return flattened[role]
        if role in in_progress:
            raise RoleHierarchyCycleError(role)
        in_progress.add(role)
        result: set[str] = set()
        for included in hierarchy.get(role, ()):
            result.add(included)
            result |= _expand(included)
        in_progress.discard(role)
        flattened[role] = result
        return result

    for role in hierarchy:
        _expand(role)

    return flattened


@dataclass(frozen=True)
class IRProviderRelation:
    collection: str
    match: dict[str, str] = field(default_factory=dict)
    id_field: str = "id"
    match_types: dict[str, str] = field(default_factory=dict)


CREDENTIAL_PROVIDERS = frozenset({"password", "apiKey"})


@dataclass(frozen=True)
class IRProviderBinding:
    provider: str
    identifier: str
    claim_mapping: dict[str, str] = field(default_factory=dict)
    auto_provision: bool = True
    relations: dict[str, IRProviderRelation] = field(default_factory=dict)
    field_types: dict[str, str] = field(default_factory=dict)

    @property
    def stores_credential(self) -> bool:
        """``password`` and ``apiKey`` bindings take their secret from a body field named after the provider."""
        return self.provider in CREDENTIAL_PROVIDERS


@dataclass(frozen=True)
class IRIdentityCollection:
    name: str
    bindings: tuple[IRProviderBinding, ...]
    roles: IRRolesConfig | None = None
    roles_field: str | None = None
    login: bool = True

    @property
    def has_password(self) -> bool:
        return any(b.provider == "password" for b in self.bindings)

    @property
    def serves_login(self) -> bool:
        return self.login and self.has_password

    def default_role(self, collection: IRCollection) -> str | None:
        """The role of a record whose creator may not choose one."""
        if self.roles is not None:
            return self.roles.default
        return collection.fields[self.roles_field].get("default") if self.roles_field else None

    @property
    def has_api_key(self) -> bool:
        return any(b.provider == "apiKey" for b in self.bindings)

    def get_binding(self, provider: str) -> "IRProviderBinding | None":
        return next((b for b in self.bindings if b.provider == provider), None)

    def issues_sessions(self, providers: Mapping[str, IRProvider]) -> bool:
        """Password login and every login flow the app runs itself end in an app-issued session."""
        return self.has_password or any(
            not providers[b.provider].is_idp for b in self.bindings if b.provider in providers
        )


@dataclass(frozen=True)
class IRDocument:
    version: str
    api: IRApi
    collections: dict[str, IRCollection]
    routes: list[IRRoute]
    identityCollections: dict[str, IRIdentityCollection]
    dtos: dict[str, IRDto] = field(default_factory=dict)
    services: dict[str, IRService] = field(default_factory=dict)
    service_bases: dict[str, IRServiceBase] = field(default_factory=dict)
    providers: dict[str, IRProvider] = field(default_factory=dict)
    mongo: IRMongo = field(default_factory=IRMongo)
    datastores: dict[str, IRDatastore] = field(default_factory=dict)
    default_datastore: str = "default"
    deploy: IRDeploy | None = None
    repositories: dict[str, IRRepository] = field(default_factory=dict)
    policies: dict[str, IRPolicy] = field(default_factory=dict)
    session: IRSession = field(default_factory=IRSession)
    ui_config: dict[str, Any] | None = None
    vendored_imports: tuple[IRVendoredImport, ...] = ()
    vendored_requirements: tuple[str, ...] = ()
    file_stores: dict[str, IRFileStore] = field(default_factory=dict)
    default_file_store: str | None = None
    file_routes: tuple[IRFileRoute, ...] = ()
    bulk_routes: tuple[IRBulkRoute, ...] = ()
    mcp: IRMcp | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @property
    def has_ui(self) -> bool:
        return self.ui_config is not None

    @property
    def has_files(self) -> bool:
        return any(collection.files for collection in self.collections.values())
