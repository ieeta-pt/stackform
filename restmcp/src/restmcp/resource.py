"""Declarative description of a REST resource: its read paths, paging, guards and bulk writes."""

from collections.abc import Mapping
from dataclasses import dataclass
from string import Formatter
from typing import Any, Literal
from urllib.parse import quote

BulkKind = Literal["update", "delete", "create"]
PagingStrategy = Literal["offset", "keyset"]


def placeholders(path: str) -> tuple[str, ...]:
    """Names of the ``{placeholders}`` in ``path``, in order of appearance."""
    return tuple(field for _, field, _, _ in Formatter().parse(path) if field)


def format_path(path: str, args: Mapping[str, Any]) -> str:
    """``path`` with each placeholder replaced by its percent-encoded value in ``args``."""
    return path.format_map({name: quote(str(args[name]), safe="") for name in placeholders(path)})


@dataclass(frozen=True, slots=True)
class Paging:
    """How a list route pages its records.

    Attributes:
        strategy: ``offset`` takes ``limit`` and ``offset``; ``keyset`` takes ``limit`` and ``after``.
        default: Page size when the caller sends no ``limit``.
        max: Largest ``limit`` the route accepts.
        sort: Values the route accepts in ``sort``; empty means no ``sort`` argument.
    """

    strategy: PagingStrategy
    default: int
    max: int
    sort: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class BulkOp:
    """A bulk route that runs one single-record route once per item.

    Attributes:
        op: Which single-record route the bulk route runs.
        path: Path of the bulk route; ``{placeholders}`` become required tool arguments.
        fields: Fields an ``update`` patch may set; any other key is rejected.
        max: Most items or ids the route accepts in one request.
    """

    op: BulkKind
    path: str
    fields: tuple[str, ...] = ()
    max: int = 200


@dataclass(frozen=True, slots=True)
class Choice:
    """Restricts an argument to the values the caller can list upstream.

    Attributes:
        arg: Tool argument being restricted.
        path: Upstream list whose items hold the allowed values.
        key: Field of each listed item holding an allowed value; ``None`` when the listed items
            are the values themselves.
        paging: How ``path`` pages; every page is read. ``None`` for a route answering every record.
    """

    arg: str
    path: str
    key: str | None = "id"
    paging: Paging | None = None

    def value(self, item: Any) -> str:
        """The allowed value that ``item`` lists."""
        return str(item if self.key is None else item[self.key])


@dataclass(frozen=True, slots=True)
class Resource:
    """A collection exposed by the upstream API.

    Attributes:
        name: Snake-case identifier used to name the generated tools.
        description: Human-readable summary shown to the LLM.
        path: List path; ``None`` for an item-only resource.
        item_path: Single-record path; ``None`` for a list-only resource.
        fallback_paths: List paths tried in order after ``path`` answers 403, for APIs that
            expose narrower views of the same data to less privileged roles.
        paging: How ``path`` pages; ``None`` for a route answering every record at once.
        omit: Fields stripped from every listed item and from the single item.
        choices: Arguments restricted to values the caller can list.
        writes: Bulk routes exposed as write tools when writes are allowed.
    """

    name: str
    description: str
    path: str | None = None
    item_path: str | None = None
    fallback_paths: tuple[str, ...] = ()
    paging: Paging | None = None
    omit: frozenset[str] = frozenset()
    choices: tuple[Choice, ...] = ()
    writes: tuple[BulkOp, ...] = ()

    def __post_init__(self) -> None:
        if self.path is None and self.item_path is None:
            raise ValueError(f"Resource {self.name!r} needs a path or an item_path.")
        if self.path is None and self.fallback_paths:
            raise ValueError(f"Resource {self.name!r} declares fallback_paths without a path.")
