"""Bulk routes: one request running a create, update or delete route once per item.

Items run in order and independently; each result carries the status code the
single route would have answered. A 401 answers the whole request.
"""

import logging
from collections import Counter
from collections.abc import Awaitable, Callable, Iterator, Mapping
from dataclasses import dataclass
from typing import Annotated, Any, ClassVar

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, create_model

STATUSES = {200: "ok", 403: "forbidden", 404: "not_found", 409: "conflict", 422: "invalid"}
SUMMARY_KEYS = {"ok": "ok", "forbidden": "forbidden", "not_found": "notFound", "invalid": "invalid", "conflict": "conflict", "error": "error"}

Outcomes = Mapping[type[BaseException], int]

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class BulkItem:
    index: int
    body: dict[str, Any] | None
    id: str | None = None

    def result(self, code: int, **detail: Any) -> dict[str, Any]:
        return {
            "index": self.index,
            **({} if self.id is None else {"id": self.id}),
            "status": STATUSES.get(code, "error"),
            "code": code,
            **{key: value for key, value in detail.items() if value is not None},
        }


def _distinct(ids: list[str]) -> list[str]:
    if len(set(ids)) < len(ids):
        raise ValueError("ids must not repeat")
    return ids


def _batch(item: Any, limit: int, *validators: AfterValidator) -> Any:
    return Annotated[list[item], Field(min_length=1, max_length=limit), *validators]


class Envelope(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reports_records: ClassVar[bool] = True

    dryRun: bool = False

    @classmethod
    def sized(cls, name: str, limit: int, fields: tuple[str, ...]) -> type["Envelope"]:
        raise NotImplementedError

    def each(self) -> Iterator[BulkItem]:
        raise NotImplementedError


class CreateEnvelope(Envelope):
    items: list[dict[str, Any]]

    @classmethod
    def sized(cls, name, limit, fields):
        return create_model(name, __base__=cls, items=(_batch(dict[str, Any], limit), ...))

    def each(self):
        return (BulkItem(index, item) for index, item in enumerate(self.items))


class UpdateEnvelope(Envelope):
    ids: list[str]
    patch: BaseModel

    @classmethod
    def sized(cls, name, limit, fields):
        patch = create_model(
            f"{name}Patch",
            __config__=ConfigDict(extra="forbid" if fields else "allow"),
            **{field: (Any, None) for field in fields},
        )
        return create_model(
            name, __base__=cls, ids=(_batch(str, limit, AfterValidator(_distinct)), ...), patch=(patch, ...)
        )

    def each(self):
        patch = self.patch.model_dump(exclude_unset=True)
        return (BulkItem(index, dict(patch), id) for index, id in enumerate(self.ids))


class DeleteEnvelope(Envelope):
    reports_records = False

    ids: list[str]

    @classmethod
    def sized(cls, name, limit, fields):
        return create_model(name, __base__=cls, ids=(_batch(str, limit, AfterValidator(_distinct)), ...))

    def each(self):
        return (BulkItem(index, None, id) for index, id in enumerate(self.ids))


ENVELOPES: dict[str, type[Envelope]] = {
    "create": CreateEnvelope,
    "update": UpdateEnvelope,
    "delete": DeleteEnvelope,
}


def envelope(name: str, operation: str, limit: int, fields: tuple[str, ...] = ()) -> type[Envelope]:
    return ENVELOPES[operation].sized(name, limit, fields)


def status_code(error: BaseException, outcomes: Outcomes) -> int | None:
    """The status ``error`` answers: its own ``status_code``, else that of its first kind in ``outcomes``."""
    code = getattr(error, "status_code", None)
    if isinstance(code, int):
        return code
    return next((code for kind, code in outcomes.items() if isinstance(error, kind)), None)


async def fan_out(
    batch: Envelope, run: Callable[[BulkItem], Awaitable[Any]], outcomes: Outcomes
) -> dict[str, Any]:
    results = [await _outcome(item, run, outcomes, batch.reports_records) for item in batch.each()]
    counts = Counter(result["status"] for result in results)
    return {
        "dryRun": batch.dryRun,
        "summary": {"total": len(results), **{key: counts[status] for status, key in SUMMARY_KEYS.items()}},
        "results": results,
    }


async def _outcome(
    item: BulkItem, run: Callable[[BulkItem], Awaitable[Any]], outcomes: Outcomes, reports: bool
) -> dict[str, Any]:
    try:
        record = await run(item)
    except Exception as error:
        code = status_code(error, outcomes)
        if code == 401:
            raise
        if code is None:
            logger.exception("bulk item %s failed", item.index)
        return item.result(code or 500, message=getattr(error, "detail", None) or str(error))
    return item.result(200, record=record if reports else None)


class DryRunRepository:
    """Answers every write as if it happened, from a read of ``inner``, which it never changes.

    Write arguments end with the payload when there is one; the key before it
    is whatever ``inner`` reads by, so any repository signature passes through.
    """

    def __init__(self, inner: Any) -> None:
        self._inner = inner

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    async def create(self, *args: Any) -> dict[str, Any]:
        return dict(args[-1])

    async def update(self, *args: Any) -> dict[str, Any] | None:
        return _merged(await self._inner.get(*args[:-1]), args[-1])

    async def replace(self, *args: Any) -> dict[str, Any] | None:
        return _merged(await self._inner.get(*args[:-1]), args[-1])

    async def update_by(self, *args: Any) -> dict[str, Any] | None:
        return _merged(await self._inner.find_one(*args[:-1]), args[-1])

    async def replace_by(self, *args: Any) -> dict[str, Any] | None:
        return _merged(await self._inner.find_one(*args[:-1]), args[-1])

    async def delete(self, *args: Any) -> dict[str, Any] | None:
        return await self._inner.get(*args)

    async def delete_by(self, *args: Any) -> dict[str, Any] | None:
        return await self._inner.find_one(*args)


def _merged(existing: dict[str, Any] | None, payload: dict[str, Any]) -> dict[str, Any] | None:
    return None if existing is None else {**existing, **payload}
