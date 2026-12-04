"""Generates list, get and bulk write tools from a table of resources, and binds hand-written tools."""

import inspect
from collections.abc import (
    AsyncIterator,
    Awaitable,
    Callable,
    Iterator,
    Mapping,
    Sequence,
)
from contextlib import suppress
from dataclasses import dataclass
from functools import partial
from hashlib import sha256
from typing import Annotated, Any, Literal, TypeVar

from cachetools import TTLCache
from mcp.types import ToolAnnotations
from pydantic import AfterValidator, Field
from typing_extensions import TypedDict

from restmcp.client import RestClient
from restmcp.errors import RestrictedError
from restmcp.product import Tool
from restmcp.resource import (
    BulkKind,
    BulkOp,
    Choice,
    Paging,
    PagingStrategy,
    Resource,
    format_path,
    placeholders,
)

Result = dict[str, Any]
ToolFn = Callable[..., Awaitable[Any]]
Send = Callable[[str], Awaitable[Result]]
T = TypeVar("T")

CHOICE_TTL = 300.0
"""Seconds a caller's allowed choice values are reused; entries are keyed by the caller's token."""

DRY_RUN_PROTOCOL = (
    "Call with dry_run=true first, show the user the per-record results (including forbidden, "
    "not_found and invalid records), and call again with dry_run=false only after the user confirms."
)

_POSITIONAL = inspect.Parameter.POSITIONAL_OR_KEYWORD
_READ_ONLY = ToolAnnotations(readOnlyHint=True)
_PAGING_ARGS = ("limit", "offset", "after", "sort")


@dataclass(frozen=True, slots=True)
class ToolSpec:
    """A ready-to-register tool."""

    name: str
    description: str
    fn: ToolFn
    annotations: ToolAnnotations


def _param(name: str, annotation: Any, default: Any = inspect.Parameter.empty) -> inspect.Parameter:
    return inspect.Parameter(name, _POSITIONAL, default=default, annotation=annotation)


def _described(annotation: Any, description: str, **constraints: Any) -> Any:
    return Annotated[annotation, Field(description=description, **constraints)]


def _with_signature(fn: ToolFn, parameters: Sequence[inspect.Parameter], returns: Any = Result) -> ToolFn:
    """Expose ``parameters`` as the tool's schema so the LLM sees typed, named arguments.

    Arguments are bound against that schema, so ``fn`` always receives every parameter with
    its declared default filled in. An object return type makes every result structured content.
    """
    signature = inspect.Signature(parameters, return_annotation=returns)

    async def bound(**args: Any) -> Any:
        call = signature.bind(**args)
        call.apply_defaults()
        return await fn(**call.arguments)

    bound.__signature__ = signature  # type: ignore[attr-defined]
    bound.__annotations__ = {p.name: p.annotation for p in parameters} | {"return": returns}
    return bound


def _restricted(message: str) -> Result:
    return {"restricted": True, "status": 403, "message": message}


async def _refusing(attempt: Awaitable[T], refusal: str) -> T | Result:
    """Await ``attempt``; a refusal of the caller's role answers the restricted result instead."""
    try:
        return await attempt
    except RestrictedError:
        return _restricted(refusal)


def _page(body: Any) -> Result:
    """Wrap a bare array as ``{items}``; envelopes pass through.

    Requested paging is not echoed: the upstream may have clamped it, and an unconfirmed page
    size would mislead end-of-data checks.
    """
    return body if isinstance(body, dict) else {"items": body}


def _without(record: Result, omit: frozenset[str]) -> Result:
    return {field: value for field, value in record.items() if field not in omit}


def _listed(item: Any, omit: frozenset[str]) -> Any:
    """A listed record without the ``omit`` fields; a listed scalar has none and passes through."""
    return _without(item, omit) if isinstance(item, dict) else item


def _path_parameters(path: str) -> list[inspect.Parameter]:
    return [
        _param(name, _described(str, f"Value of the {{{name}}} path segment."))
        for name in placeholders(path)
    ]


_CURSORS: dict[PagingStrategy, inspect.Parameter] = {
    "offset": _param("offset", _described(int, "Number of records to skip.", ge=0), 0),
    "keyset": _param(
        "after", _described(str | None, "The previous page's next token; omit for the first page."), None
    ),
}

_NEXT_PAGE: dict[PagingStrategy, Callable[[Result, int], dict[str, Any] | None]] = {
    "offset": lambda page, seen: {"offset": seen} if page["items"] else None,
    "keyset": lambda page, _: {"after": page["next"]} if page.get("next") else None,
}
"""Query of the page after ``page``, given the records read so far; ``None`` past the last page."""

_PAGING_SUMMARY: dict[PagingStrategy | None, str] = {
    None: "Answers every visible record at once.",
    "offset": "Page through the records with limit and offset.",
    "keyset": "Page with limit and after: pass the previous answer's next as after; next is null on the last page.",
}


def _paging_parameters(paging: Paging | None) -> list[inspect.Parameter]:
    if paging is None:
        return []
    limit = _param(
        "limit",
        _described(int, f"Records per page, at most {paging.max}.", ge=1, le=paging.max),
        paging.default,
    )
    sort: Any = Literal.__getitem__(paging.sort)
    sorting = [_param("sort", _described(sort | None, "Order of the records."), None)] if paging.sort else []
    return [limit, _CURSORS[paging.strategy], *sorting]


def _distinct(ids: list[str]) -> list[str]:
    if len(set(ids)) < len(ids):
        raise ValueError("ids must not repeat")
    return ids


def _ids(resource: Resource, write: BulkOp) -> list[inspect.Parameter]:
    return [
        _param(
            "ids",
            _described(
                Annotated[list[str], AfterValidator(_distinct)],
                f"Distinct identifiers of the {resource.name} records.",
                min_length=1,
                max_length=write.max,
                json_schema_extra={"uniqueItems": True},
            ),
        )
    ]


def _patch(resource: Resource, write: BulkOp) -> list[inspect.Parameter]:
    """``ids`` plus a patch whose schema admits only ``write.fields``."""
    fields = {field: str | None for field in write.fields}
    patch = TypedDict(f"{resource.name}_patch", fields, total=False, closed=True)  # type: ignore[misc]
    return [
        *_ids(resource, write),
        _param(
            "patch",
            _described(patch, f"Values set on every record; allowed keys: {', '.join(write.fields)}."),
        ),
    ]


def _items(resource: Resource, write: BulkOp) -> list[inspect.Parameter]:
    return [
        _param(
            "items",
            _described(
                list[dict[str, Any]],
                f"New {resource.name} records, one object each.",
                min_length=1,
                max_length=write.max,
            ),
        )
    ]


@dataclass(frozen=True, slots=True)
class _BulkShape:
    """How one kind of bulk route is presented as a tool."""

    summary: str
    annotations: ToolAnnotations
    payload: Callable[[Resource, BulkOp], list[inspect.Parameter]]


_BULK: dict[BulkKind, _BulkShape] = {
    "update": _BulkShape(
        "Set the same field values on many",
        ToolAnnotations(readOnlyHint=False, destructiveHint=True, idempotentHint=True),
        _patch,
    ),
    "delete": _BulkShape(
        "Delete many",
        ToolAnnotations(readOnlyHint=False, destructiveHint=True, idempotentHint=True),
        _ids,
    ),
    "create": _BulkShape(
        "Create many",
        ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=False),
        _items,
    ),
}

_DRY_RUN = _param(
    "dry_run",
    _described(
        bool,
        "Authorize and validate every record without writing; unique-key conflicts only surface "
        "on the real write. Keep true until the user has reviewed the dry-run results and "
        "confirmed the change.",
    ),
    True,
)


def _read_refusal(name: str) -> str:
    return (
        f"Access to {name} is restricted for the caller's role. "
        "This is not an empty result: the data exists but may not be disclosed."
    )


class ResourceToolset:
    """Builds ``list_<name>`` for each list path and ``get_<name>`` for each item path, plus
    ``bulk_<op>_<name>`` for each declared write when writes are allowed, and binds hand-written
    tools so their choices share the same per-caller cache.

    Tool signatures are generated rather than hand-written, so adding a resource is a one-line
    table entry. Arguments are the placeholders of the tool's own path.
    """

    def __init__(
        self, client: RestClient, resources: Sequence[Resource], allow_writes: bool = False
    ) -> None:
        self._client = client
        self._resources = resources
        self._allow_writes = allow_writes
        self._choices: TTLCache[tuple[str, str], frozenset[str]] = TTLCache(10_000, CHOICE_TTL)

    @property
    def writes(self) -> bool:
        """Whether bulk write tools are registered: writes are allowed and some resource declares one."""
        return self._allow_writes and any(resource.writes for resource in self._resources)

    def tools(self) -> Iterator[ToolSpec]:
        """Yield every generated tool."""
        for resource in self._resources:
            if resource.path is not None:
                yield self._list_tool(resource, resource.path)
            if resource.item_path is not None:
                yield self._get_tool(resource, resource.item_path)
            if self.writes:
                yield from (self._bulk_tool(resource, write) for write in resource.writes)

    def _list_tool(self, resource: Resource, path: str) -> ToolSpec:
        async def run(**args: Any) -> Result:
            query = {name: args[name] for name in _PAGING_ARGS if args.get(name) is not None}

            async def fetch(listed: str) -> Result:
                page = _page(await self._client.get(listed, params=query))
                return {**page, "items": [_listed(item, resource.omit) for item in page["items"]]}

            paths = [format_path(p, args) for p in (path, *resource.fallback_paths)]
            return await self._guarded(resource, args, paths, fetch, _read_refusal(resource.name))

        strategy = resource.paging.strategy if resource.paging else None
        return ToolSpec(
            f"list_{resource.name}",
            f"List {resource.name} as an object whose items hold the records. "
            f"{resource.description} {_PAGING_SUMMARY[strategy]}",
            _with_signature(run, [*_path_parameters(path), *_paging_parameters(resource.paging)]),
            _READ_ONLY,
        )

    def _get_tool(self, resource: Resource, item_path: str) -> ToolSpec:
        async def run(**args: Any) -> Result:
            async def fetch(item: str) -> Result:
                return _without(await self._client.get(item), resource.omit)

            return await self._guarded(
                resource, args, [format_path(item_path, args)], fetch, _read_refusal(resource.name)
            )

        return ToolSpec(
            f"get_{resource.name}",
            f"Get one {resource.name} record. {resource.description}",
            _with_signature(run, _path_parameters(item_path)),
            _READ_ONLY,
        )

    def _bulk_tool(self, resource: Resource, write: BulkOp) -> ToolSpec:
        shape = _BULK[write.op]
        payload = shape.payload(resource, write)

        async def run(**args: Any) -> Result:
            body = {p.name: args[p.name] for p in payload} | {"dryRun": args["dry_run"]}
            return await self._guarded(
                resource,
                args,
                [format_path(write.path, args)],
                partial(self._client.post, json=body),
                f"Bulk {write.op} of {resource.name} is not allowed for the caller's role; "
                "nothing was changed.",
            )

        return ToolSpec(
            f"bulk_{write.op}_{resource.name}",
            f"{shape.summary} {resource.name} records (at most {write.max}), each checked exactly "
            "like the single-record route. Returns {dryRun, summary, results} with one status per "
            f"record; nothing is written while dry_run is true. {DRY_RUN_PROTOCOL}",
            _with_signature(run, [*_path_parameters(write.path), *payload, _DRY_RUN]),
            shape.annotations,
        )

    def bind(self, tool: Tool) -> ToolSpec:
        """Turn a hand-written tool into a spec that checks its choices, then calls ``fn`` with the
        client injected into its ``RestClient`` parameters."""
        signature = inspect.signature(tool.fn, eval_str=True)
        injected = {
            name: self._client for name, p in signature.parameters.items() if p.annotation is RestClient
        }

        async def call(**args: Any) -> Any:
            await self._check(tool.choices, args)
            return await tool.fn(**args, **injected)

        async def run(**args: Any) -> Any:
            return await _refusing(call(**args), _read_refusal(tool.name))

        return ToolSpec(
            tool.name,
            tool.description,
            _with_signature(
                run,
                [p for p in signature.parameters.values() if p.name not in injected],
                signature.return_annotation,
            ),
            ToolAnnotations(readOnlyHint=tool.read_only),
        )

    async def _guarded(
        self,
        resource: Resource,
        args: Mapping[str, Any],
        paths: Sequence[str],
        send: Send,
        refusal: str,
    ) -> Result:
        """Check choices, then try ``paths`` in order; a refused choice or a final 403 is restricted."""
        return await _refusing(self._first_allowed(resource, args, paths, send), refusal)

    async def _first_allowed(
        self, resource: Resource, args: Mapping[str, Any], paths: Sequence[str], send: Send
    ) -> Result:
        await self._check(resource.choices, args)
        *preferred, last = paths
        for path in preferred:
            with suppress(RestrictedError):
                return await send(path)
        return await send(last)

    async def _check(self, choices: Sequence[Choice], args: Mapping[str, Any]) -> None:
        """Raise ``RestrictedError`` when an argument holds a value its choice does not list."""
        for choice in choices:
            if choice.arg in args and str(args[choice.arg]) not in await self._allowed(choice):
                raise RestrictedError(choice.arg)

    async def _allowed(self, choice: Choice) -> frozenset[str]:
        """Values ``choice`` reads from the caller's listing of ``choice.path``, cached per token."""
        caller = sha256((await self._client.authorization()).encode()).hexdigest()
        allowed = self._choices.get((caller, choice.path))
        if allowed is None:
            pages = self._pages(choice.path, choice.paging)
            allowed = frozenset([choice.value(item) async for page in pages for item in page])
            self._choices[caller, choice.path] = allowed
        return allowed

    async def _pages(self, path: str, paging: Paging | None) -> AsyncIterator[list[Result]]:
        """The records of every page of ``path``, read ``paging.max`` at a time when it pages."""
        if paging is None:
            yield _page(await self._client.get(path))["items"]
            return
        query: dict[str, Any] | None = {}
        read = 0
        while query is not None:
            page = _page(await self._client.get(path, params={"limit": paging.max, **query}))
            read += len(page["items"])
            yield page["items"]
            query = _NEXT_PAGE[paging.strategy](page, read)

