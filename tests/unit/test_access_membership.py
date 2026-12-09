import pytest

from yaml_api_generator.parsers.when_parser import parse_when_expr
from yaml_api_generator.runtime.access import (
    EVERY_ROW,
    NO_ROW,
    Field,
    FieldHas,
    FieldIn,
    member_of,
)
from yaml_api_generator.server.common.when_eval import when_predicate

_USER = {"roles": ["offline_access", "org-admin"], "record": {"organizationId": "o1"}}
_RECORD = Field(())


def _predicate(raw: str, **symbols):
    expr, errors = parse_when_expr(raw, "test")
    assert not errors
    return when_predicate(expr, {"user": _USER, "target": _RECORD, **symbols})


def test_held_role_folds_to_constant():
    assert _predicate("'org-admin' in user.roles") == EVERY_ROW
    assert _predicate("'owner' in user.roles") == NO_ROW


def test_role_and_record_condition_becomes_row_predicate():
    predicate = _predicate("'org-admin' in user.roles and target.organizationId equals user.record.organizationId")
    assert predicate.matches({"organizationId": "o1"})
    assert not predicate.matches({"organizationId": "o2"})
    assert predicate.mongo() == {"organizationId": "o1"}


def test_missing_role_denies_every_row():
    predicate = _predicate("'owner' in user.roles and target.organizationId equals user.record.organizationId")
    assert predicate == NO_ROW


def test_record_field_in_held_roles_is_a_value_filter():
    predicate = _predicate("target.role in user.roles")
    assert isinstance(predicate, FieldIn)
    assert predicate.matches({"role": "org-admin"})
    assert not predicate.matches({"role": "owner"})
    assert predicate.mongo() == {"role": {"$in": ["offline_access", "org-admin"]}}


def test_value_in_record_list_field_matches_arrays():
    predicate = _predicate("'org-admin' in target.tags")
    assert isinstance(predicate, FieldHas)
    assert predicate.matches({"tags": ["a", "org-admin"]})
    assert not predicate.matches({"tags": ["a"]})
    assert not predicate.matches({})
    assert predicate.mongo() == {"tags": "org-admin"}


def test_value_in_record_list_field_is_rejected_for_sql():
    sa = pytest.importorskip("sqlalchemy")
    table = sa.Table("rows", sa.MetaData(), sa.Column("tags", sa.String))
    with pytest.raises(ValueError, match="list field 'tags'"):
        _predicate("'x' in target.tags").sql(table)


def test_record_field_in_record_field_is_rejected():
    with pytest.raises(ValueError, match="list field"):
        member_of(Field(("a",)), Field(("b",)))


def test_absent_collection_holds_nothing():
    assert member_of("x", None) == NO_ROW
