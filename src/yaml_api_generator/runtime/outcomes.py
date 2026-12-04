"""How an error answers over HTTP: its status code and the detail its body shows."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any


def _own_detail(error: BaseException) -> Any:
    return getattr(error, "detail", None) or str(error)


@dataclass(frozen=True)
class Outcome:
    code: int
    detail: Callable[[Any], Any] = str


Outcomes = Mapping[type[BaseException], Outcome]

INTERNAL_ERROR = Outcome(500, lambda _: "Internal Server Error")


def outcome_of(error: BaseException, outcomes: Outcomes) -> Outcome | None:
    """The outcome ``error`` answers: its own ``status_code``, else that of its first kind in ``outcomes``."""
    code = getattr(error, "status_code", None)
    if isinstance(code, int):
        return Outcome(code, _own_detail)
    return next((outcome for kind, outcome in outcomes.items() if isinstance(error, kind)), None)
