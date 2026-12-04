"""Bulk routes derived from a controller's create, update and delete routes, and the specs that cannot derive them."""

import pytest
import yaml

from tests.conftest import VALID_DIR
from yaml_api_generator.generators.backend.context_builder import build_context
from yaml_api_generator.generators.backend.drf.generator import DRFGenerator
from yaml_api_generator.generators.backend.raw.generator import RawASGIGenerator
from yaml_api_generator.parsers.yaml_parser import ConfigErrors, load_and_generate_ir


def _ir(tmp_path, mutate=lambda spec: None):
    spec = yaml.safe_load((VALID_DIR / "bulk-routes.yaml").read_text())
    mutate(spec)
    path = tmp_path / "spec.yaml"
    path.write_text(yaml.safe_dump(spec, sort_keys=False))
    return load_and_generate_ir(str(path)).ir


def _bulk(spec):
    return spec["controllers"]["posts"]["bulk"]


def _routes(spec):
    return spec["controllers"]["posts"]["routes"]


def test_each_entry_derives_a_post_route_beside_its_source(tmp_path):
    ir = _ir(tmp_path)

    assert [(route.path, route.operation, route.fields, route.max) for route in ir.bulk_routes] == [
        ("/api/v1/posts/bulk/create", "create", (), 200),
        ("/api/v1/posts/bulk/update", "update", ("title",), 50),
        ("/api/v1/posts/bulk/delete", "delete", (), 200),
    ]
    assert all(route.source in ir.routes and route.method == "POST" for route in ir.bulk_routes)


def test_generated_descriptor_keeps_the_path_relative_to_the_api_prefix(tmp_path):
    context = build_context(_ir(tmp_path))

    assert [(route.relative_path, route.envelope_name) for route in context.bulk_routes] == [
        ("/posts/bulk/create", "BulkCreatePosts"),
        ("/posts/bulk/update", "BulkUpdatePosts"),
        ("/posts/bulk/delete", "BulkDeletePosts"),
    ]


@pytest.mark.parametrize(
    "mutate, code, op",
    [
        (lambda spec: _routes(spec).pop("delete"), "BULK_ROUTE_MISSING", "delete"),
        (lambda spec: _routes(spec)["update"].update(service="publish"), "BULK_OPERATION_UNSUPPORTED", "update"),
        (lambda spec: _routes(spec)["delete"].update(path="/{id}/gone"), "BULK_OPERATION_UNSUPPORTED", "delete"),
        (lambda spec: _bulk(spec)["update"].update(fields=["rating"]), "BULK_FIELD_UNKNOWN", "update"),
        (lambda spec: _bulk(spec).update(delete={"fields": ["title"]}), "BULK_FIELDS_UNSUPPORTED", "delete"),
        (
            lambda spec: _routes(spec).update(clash={"service": "publish", "method": "POST", "path": "/bulk/create"}),
            "BULK_PATH_COLLISION",
            "create",
        ),
    ],
    ids=["missing-route", "handler", "path", "unknown-field", "fields-on-delete", "collision"],
)
def test_invalid_entry_is_rejected_at_its_location(tmp_path, mutate, code, op):
    with pytest.raises(ConfigErrors) as raised:
        _ir(tmp_path, mutate)

    assert [(error.code, error.path) for error in raised.value.errors] == [(code, f"controllers.posts.bulk.{op}")]


def test_access_is_never_restated(tmp_path):
    with pytest.raises(ConfigErrors) as raised:
        _ir(tmp_path, lambda spec: _bulk(spec)["update"].update(access="public"))

    errors = raised.value.errors
    assert {(error.code, error.path) for error in errors} == {("SCHEMA_VALIDATION_ERROR", "controllers.posts.bulk.update")}
    assert any("inherits the access of its source route" in error.message for error in errors)


def test_entity_with_file_fields_cannot_run_in_bulk(tmp_path):
    def with_files(spec):
        del spec["mongo"]
        spec["datastores"] = {
            "main": {"type": "mongodb", "default": True},
            "uploads": {"type": "filesystem", "path": "./uploads"},
        }
        spec["entities"]["post"]["fields"]["cover"] = {"type": "file"}

    with pytest.raises(ConfigErrors) as raised:
        _ir(tmp_path, with_files)

    assert {error.code for error in raised.value.errors} == {"BULK_OPERATION_UNSUPPORTED"}


@pytest.mark.parametrize("generator, name", [(DRFGenerator, "drf"), (RawASGIGenerator, "raw")], ids=["drf", "raw"])
def test_backends_without_bulk_refuse_before_emitting(tmp_path, generator, name):
    output = tmp_path / "out"

    with pytest.raises(ConfigErrors) as raised:
        generator().generate(build_context(_ir(tmp_path)), output)

    assert {error.code for error in raised.value.errors} == {"BULK_UNSUPPORTED_TARGET"}
    assert not output.exists()
