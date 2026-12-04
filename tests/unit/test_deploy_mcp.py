"""The Docker deploy bundle runs the spec's MCP server as an mcp compose service next to the backend."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from tests.conftest import FIXTURES_DIR
from tests.unit.support.snapshots import SNAPSHOTS, assert_matches_snapshot, tree
from yaml_api_generator.generators.deploy.generate import generate_deploy
from yaml_api_generator.generators.mcp.generator import generate_mcp
from yaml_api_generator.parsers.yaml_parser import generate_ir

SPEC = FIXTURES_DIR / "mcp" / "trustrisk.yaml"
PREFIX = "TRUSTRISK_MCP_"
CLIENT_SECRET = f"{PREFIX}CLIENT_SECRET"
ALLOW_WRITES = f"{PREFIX}ALLOW_WRITES"


def _without_mcp(spec):
    del spec["mcp"]


CASES = {"mcp": lambda spec: None, "plain": _without_mcp}


def _bundle(case: str, output: Path) -> Path:
    spec = yaml.safe_load(SPEC.read_text())
    spec["deploy"] = {"runtime": "docker", "name": "trustrisk"}
    CASES[case](spec)
    ir = generate_ir(spec, SPEC.parent).ir
    generate_deploy(ir, "main:app", "localhost", "ubuntu", "~/.ssh/id_rsa", str(output), SPEC.parent)
    return output


def _compose(bundle: Path) -> dict:
    return yaml.safe_load((bundle / "docker-compose.yml").read_text())


@pytest.mark.parametrize("case", CASES)
def test_bundle_matches_the_snapshot(case, tmp_path):
    assert_matches_snapshot(_bundle(case, tmp_path / "deploy"), SNAPSHOTS / "deploy" / case)


def test_mcp_service_runs_the_generated_server_next_to_the_backend(tmp_path):
    assert _compose(_bundle("mcp", tmp_path))["services"]["mcp"] == {
        "build": "./mcp",
        "environment": [
            f"{PREFIX}API_URL=${{{PREFIX}API_URL:-http://app:8000/api/v1}}",
            f"{PREFIX}RESOURCE_URL=${{{PREFIX}RESOURCE_URL:-https://mcp.trustiant.example/trustrisk/mcp}}",
            f"{PREFIX}CLIENT_ID=${{{PREFIX}CLIENT_ID:-trustrisk-mcp}}",
            f"{PREFIX}AUDIENCE=${{{PREFIX}AUDIENCE:-trustrisk}}",
            f"{PREFIX}SCOPE=${{{PREFIX}SCOPE:-mcp:trustrisk}}",
            f"{PREFIX}PORT=${{{PREFIX}PORT:-8002}}",
            f"{PREFIX}ISSUER_URL=${{{PREFIX}ISSUER_URL}}",
            f"{CLIENT_SECRET}=${{{CLIENT_SECRET}}}",
            ALLOW_WRITES,
        ],
        "ports": [f"${{{PREFIX}PORT:-8002}}:${{{PREFIX}PORT:-8002}}"],
        "depends_on": ["app"],
        "restart": "unless-stopped",
    }


def test_client_secret_is_a_deploy_secret_without_a_value(tmp_path):
    bundle = _bundle("mcp", tmp_path)
    assignments = {
        line.strip(" -")
        for text in tree(bundle).values()
        for line in text.splitlines()
        if line.strip(" -").startswith(f"{CLIENT_SECRET}=")
    }

    assert assignments == {
        f"{CLIENT_SECRET}=",
        f"{CLIENT_SECRET}=your_value_here",
        f"{CLIENT_SECRET}=${{{CLIENT_SECRET}}}",
        f"{CLIENT_SECRET}={{{{ generated_secrets['{CLIENT_SECRET}'] }}}}",
    }


def test_allow_writes_is_left_to_the_environment(tmp_path):
    bundle = _bundle("mcp", tmp_path)

    assert ALLOW_WRITES not in (bundle / ".env.example").read_text()
    assert ALLOW_WRITES not in (bundle / "roles" / "app" / "templates" / "env.j2").read_text()


def _resolved_mcp_environment(bundle: Path, **overrides: str) -> dict[str, str | None]:
    generate_mcp(generate_ir(yaml.safe_load(SPEC.read_text()), SPEC.parent).ir, bundle / "mcp")
    shutil.copy(bundle / ".env.example", bundle / ".env")
    env = {"PATH": "/usr/bin:/bin", **overrides}
    config = subprocess.run(
        ["docker", "compose", "config", "--format", "json"],
        cwd=bundle, env=env, check=True, capture_output=True, text=True,
    )
    return json.loads(config.stdout)["services"]["mcp"]["environment"]


@pytest.mark.skipif(shutil.which("docker") is None, reason="docker is not installed")
def test_compose_config_validates_with_spec_defaults(tmp_path):
    environment = _resolved_mcp_environment(_bundle("mcp", tmp_path))

    assert environment[f"{PREFIX}AUDIENCE"] == "trustrisk"
    assert environment[f"{PREFIX}API_URL"] == "http://app:8000/api/v1"
    assert environment[ALLOW_WRITES] is None


@pytest.mark.skipif(shutil.which("docker") is None, reason="docker is not installed")
def test_environment_overrides_the_spec_defaults(tmp_path):
    environment = _resolved_mcp_environment(
        _bundle("mcp", tmp_path), **{f"{PREFIX}AUDIENCE": "trustrisk-staging", ALLOW_WRITES: "true"}
    )

    assert environment[f"{PREFIX}AUDIENCE"] == "trustrisk-staging"
    assert environment[ALLOW_WRITES] == "true"
