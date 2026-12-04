"""Tests for role requirements and where-bound records in access rules.

Roles are required through the ``<entity>:<role>`` shorthand or, in 0.3, a long-form
rule's ``role:`` key, which composes with ``given:``, ``when:`` and ``bind:``.
"""

import pytest
import yaml

from yaml_api_generator.generators.backend.compile_context import AccessRuleDescriptor
from yaml_api_generator.generators.backend.fastapi.access_filters import rule_to_predicate
from yaml_api_generator.runtime import access
from yaml_api_generator.runtime.access import EVERY_ROW, NO_ROW
from yaml_api_generator.parsers.transformers.access_validation import validate_spec_access
from yaml_api_generator.parsers.yaml_parser import ConfigErrors, load_and_generate_ir


def test_role_compiles_to_a_principal_role_guard():
    condition = rule_to_predicate(
        AccessRuleDescriptor(principal="identity:users", required_role="org-admin")
    )
    scope = {**vars(access), "_principal_has_role": lambda principal, role: role in principal["roles"]}
    assert eval(condition, {**scope, "principal": {"identity_collection": "users", "roles": ["org-admin"]}}) == EVERY_ROW
    assert eval(condition, {**scope, "principal": {"identity_collection": "users", "roles": []}}) == NO_ROW
    assert eval(condition, {**scope, "principal": {"identity_collection": "admins", "roles": ["org-admin"]}}) == NO_ROW


_SPEC = """
    version: "0.3"
    entities:
      user:
        type: auth
        auth:
          identifier: id
          via: password
          roles: roles
        fields:
          id: { type: id }
          organizationId: { type: string }
          roles: { type: enum, values: [org-admin], readonly: true }
      post:
        fields:
          id: { type: id }
          organizationId: { type: string }
    repositories:
      users:
        entity: user
      posts:
        entity: post
        operations:
          listScoped:
            query:
              command: find
              filter:
                organizationId: $organizationId
    services:
      listPosts:
        repository: posts
        operation: listScoped
        input:
          organizationId: string
        with:
          organizationId: $organizationId
    controllers:
      posts:
        base_path: /posts
        routes:
          listScoped:
            method: GET
            path: ""
            service: listPosts
            access:
              - given:
                  principal: identity:user
                bind:
                  organizationId: $principal.record.organizationId
"""


def _with_role(role: str) -> dict:
    spec = yaml.safe_load(_SPEC)
    spec["controllers"]["posts"]["routes"]["listScoped"]["access"][0]["role"] = role
    return spec


def _load(tmp_path, spec: dict):
    path = tmp_path / "api.yaml"
    path.write_text(yaml.safe_dump(spec))
    return load_and_generate_ir(path)


def _error_codes(tmp_path, spec: dict) -> list[str]:
    with pytest.raises(ConfigErrors) as exc_info:
        _load(tmp_path, spec)
    return [error.code for error in exc_info.value.errors]


def test_long_form_role_reaches_the_ir_alongside_bind(tmp_path):
    rule = _load(tmp_path, _with_role("org-admin")).ir.routes[0].access_rules[0]

    assert (rule.principal, rule.required_role, set(rule.bind)) == (
        "identity:users", "org-admin", {"organizationId"}
    )


def test_long_form_role_rejected_by_the_0_2_schema(tmp_path):
    spec = _with_role("org-admin")
    spec["version"] = "0.2"
    spec["services"]["listPosts"].pop("input")
    spec["services"]["listPosts"].pop("with")
    spec["controllers"]["posts"]["routes"]["listScoped"]["access"][0].pop("bind")

    assert _error_codes(tmp_path, spec) == ["SCHEMA_VALIDATION_ERROR"]


def test_long_form_role_requires_an_identity_binding(tmp_path):
    spec = _with_role("org-admin")
    rule = spec["controllers"]["posts"]["routes"]["listScoped"]["access"][0]
    rule["given"] = {"req": "request"}
    rule.pop("bind")

    assert "ACCESS_ROLE_WITHOUT_IDENTITY" in _error_codes(tmp_path, spec)


def test_undeclared_long_form_role_is_rejected():
    errors = validate_spec_access(_with_role("ghost-admin"))

    assert [(error.code, "ghost-admin" in error.message) for error in errors] == [("ACCESS_RULE_INVALID", True)]


def test_rules_differing_only_in_role_are_not_contradictory():
    spec = _with_role("org-admin")
    spec["entities"]["user"]["fields"]["roles"]["values"].append("auditor")
    rules = spec["controllers"]["posts"]["routes"]["listScoped"]["access"]
    rules.append({**rules[0], "role": "auditor", "then": "deny"})

    assert validate_spec_access(spec) == []


def test_where_bound_document_is_available_to_create_rule():
    spec = yaml.safe_load(_SPEC)
    route = spec["controllers"]["posts"]["routes"].pop("listScoped")
    route["method"] = "POST"
    route["access"][0]["given"]["scope"] = (
        "posts where organizationId = $principal.record.organizationId"
    )
    route["access"][0]["when"] = (
        "scope.organizationId equals principal.record.organizationId"
    )
    spec["controllers"]["posts"]["operations"] = {"create": route}

    assert validate_spec_access(spec) == []


def test_implicit_current_document_remains_unavailable_to_create_rule():
    spec = yaml.safe_load(_SPEC)
    route = spec["controllers"]["posts"]["routes"].pop("listScoped")
    route["access"][0]["given"]["scope"] = "posts"
    route["access"][0]["when"] = (
        "scope.organizationId equals principal.record.organizationId"
    )
    spec["controllers"]["posts"]["operations"] = {"create": route}

    assert "ACCESS_RULE_INVALID" in {
        error.code for error in validate_spec_access(spec)
    }
