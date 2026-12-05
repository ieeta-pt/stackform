"""Python source for IR dataclasses that the generated app rebuilds as their runtime twins."""

from dataclasses import MISSING, Field, fields, is_dataclass
from typing import Any

_IR_PREFIX = "IR"


def py_constructor(value: Any) -> str:
    """`IRFileField(...)` becomes the source of `FileField(...)`, recursively through dicts,
    tuples and frozensets; frozenset members are sorted so the source is stable across runs.

    Fields left at their default are omitted, so a runtime twin must share the defaults of its IR twin."""
    if isinstance(value, dict):
        entries = ", ".join(f"{py_constructor(key)}: {py_constructor(item)}" for key, item in value.items())
        return f"{{{entries}}}"
    if isinstance(value, tuple):
        items = ", ".join(map(py_constructor, value))
        return f"({items},)" if len(value) == 1 else f"({items})"
    if isinstance(value, frozenset):
        members = ", ".join(sorted(map(py_constructor, value)))
        return f"frozenset({{{members}}})" if value else "frozenset()"
    if not is_dataclass(value):
        return repr(value)
    arguments = ", ".join(f"{name}={py_constructor(argument)}" for name, argument in _arguments(value).items())
    return f"{_runtime_name(value)}({arguments})"


def constructor_names(value: Any) -> frozenset[str]:
    """The runtime classes `py_constructor(value)` calls, for the import that brings them in scope."""
    if isinstance(value, dict):
        return frozenset().union(*map(constructor_names, (*value, *value.values())))
    if isinstance(value, (tuple, frozenset)):
        return frozenset().union(*map(constructor_names, value))
    if not is_dataclass(value):
        return frozenset()
    return frozenset({_runtime_name(value)}).union(*map(constructor_names, _arguments(value).values()))


def _arguments(value: Any) -> dict[str, Any]:
    """The fields of the dataclass ``value`` that differ from their default."""
    return {
        spec.name: argument for spec in fields(value) if (argument := getattr(value, spec.name)) != _default(spec)
    }


def _default(spec: Field) -> Any:
    return spec.default if spec.default_factory is MISSING else spec.default_factory()


def _runtime_name(value: Any) -> str:
    return type(value).__name__.removeprefix(_IR_PREFIX)
