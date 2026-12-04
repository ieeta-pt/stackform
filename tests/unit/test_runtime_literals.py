"""Python source of IR values, rebuilt by generated code as their runtime twins."""

from yaml_api_generator.generators.runtime_literals import constructor_names, py_constructor
from yaml_api_generator.ir import IRPageSize, IRPagination, IRSortKey


def test_tuples_render_their_items_as_runtime_constructors():
    assert py_constructor((IRSortKey("name", "desc"),)) == "(SortKey(field='name', dir='desc'),)"
    assert py_constructor(("a", "b")) == "('a', 'b')"
    assert py_constructor(()) == "()"


def test_fields_left_at_their_default_are_omitted():
    assert py_constructor(IRPagination("offset", IRPageSize(10, 50))) == (
        "Pagination(strategy='offset', size=PageSize(default=10, max=50))"
    )


def test_frozensets_render_sorted_so_the_source_is_stable():
    assert py_constructor(frozenset({"notes", "score", "internal"})) == "frozenset({'internal', 'notes', 'score'})"
    assert py_constructor(frozenset()) == "frozenset()"


def test_constructor_names_are_every_runtime_class_the_source_calls():
    pagination = IRPagination("keyset", IRPageSize(10, 50), sort=(IRSortKey("id"),))

    assert constructor_names({"page": (pagination,)}) == {"Pagination", "PageSize", "SortKey"}
