"""deploy.services entries reach docker-compose.yml as opaque Compose service definitions."""

import pytest
import yaml
from click.testing import CliRunner

from tests.conftest import INVALID_DIR, VALID_DIR
from yaml_api_generator.cli import cli
from yaml_api_generator.parsers.yaml_parser import ConfigErrors, load_and_generate_ir

SERVICE = {
    "image": "example/cache:1",
    "mem_limit": "256m",
    "x-future-key": {"nested": ["kept", 1, True]},
    "healthcheck": {"test": ["CMD", "true"], "interval": "5s"},
    "volumes": ["./cache:/data"],
}


@pytest.mark.parametrize("version", ["v02", "v03"])
def test_services_are_emitted_verbatim(tmp_path, version):
    spec = yaml.safe_load((VALID_DIR / f"{version}-deploy-postgres.yaml").read_text())
    spec["deploy"] = {"runtime": "docker", "services": {"cache": SERVICE}}
    path = tmp_path / "spec.yaml"
    path.write_text(yaml.safe_dump(spec))

    result = CliRunner().invoke(cli, ["build", str(path), "deploy", "-o", str(tmp_path / "bundle")])

    assert result.exit_code == 0, result.output
    compose = yaml.safe_load((tmp_path / "bundle" / "docker-compose.yml").read_text())
    assert compose["services"]["cache"] == SERVICE


def test_service_must_be_a_mapping():
    with pytest.raises(ConfigErrors) as raised:
        load_and_generate_ir(str(INVALID_DIR / "deploy-service-not-mapping.yaml"))
    assert [error.code for error in raised.value.errors] == ["SCHEMA_VALIDATION_ERROR"]
