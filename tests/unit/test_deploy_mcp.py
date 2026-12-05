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
ISSUER_URL = f"{PREFIX}ISSUER_URL"
AUDIENCE = f"{PREFIX}AUDIENCE"
ALLOW_WRITES = f"{PREFIX}ALLOW_WRITES"
ISSUER = "https://idp.example/realms/trustrisk"
DECLARED_ISSUER = "https://auth.trustiant.example/realms/trustiant"
MCP_ENV = "mcp.env"

requires_docker = pytest.mark.skipif(shutil.which("docker") is None, reason="docker is not installed")
requires_ansible = pytest.mark.skipif(shutil.which("ansible") is None, reason="ansible is not installed")


def _without_mcp(spec):
    del spec["mcp"]


def _without_urls(spec):
    del spec["mcp"]["api"], spec["mcp"]["issuer"]


CASES = {"mcp": lambda spec: None, "plain": _without_mcp, "undeclared": _without_urls}


def _bundle(case: str, output: Path, port: int = 8000) -> Path:
    spec = yaml.safe_load(SPEC.read_text())
    spec["deploy"] = {"runtime": "docker", "name": "trustrisk", "port": port}
    CASES[case](spec)
    ir = generate_ir(spec, SPEC.parent).ir
    generate_deploy(ir, "main:app", "localhost", "ubuntu", "~/.ssh/id_rsa", str(output), SPEC.parent)
    return output


def _compose(bundle: Path) -> dict:
    return yaml.safe_load((bundle / "docker-compose.yml").read_text())


def _read_env(path: Path) -> dict[str, str]:
    return dict(line.split("=", 1) for line in path.read_text().splitlines())


@pytest.mark.parametrize("case", ["mcp", "plain"])
def test_bundle_matches_the_snapshot(case, tmp_path):
    assert_matches_snapshot(_bundle(case, tmp_path / "deploy"), SNAPSHOTS / "deploy" / case)


def test_mcp_service_reads_only_its_own_env_file(tmp_path):
    assert _compose(_bundle("mcp", tmp_path))["services"]["mcp"] == {
        "build": "./mcp",
        "env_file": [MCP_ENV],
        "ports": ["${MCP_PORT:-8002}:8002"],
        "depends_on": ["app"],
        "restart": "unless-stopped",
    }


def test_mcp_settings_stay_out_of_the_backend_env(tmp_path):
    bundle = _bundle("mcp", tmp_path)

    for backend_env in (".env.example", "roles/app/templates/env.j2"):
        assert PREFIX not in (bundle / backend_env).read_text()


def test_client_secret_is_read_from_the_provider_issued_file(tmp_path):
    bundle = _bundle("mcp", tmp_path)
    assignments = {
        line.strip(" -")
        for text in tree(bundle).values()
        for line in text.splitlines()
        if line.strip(" -").startswith(f"{CLIENT_SECRET}=")
    }

    assert assignments == {
        f"{CLIENT_SECRET}=",
        f"{CLIENT_SECRET}={{{{ lookup('ansible.builtin.file', playbook_dir + '/.secrets/{CLIENT_SECRET}') }}}}",
    }


@pytest.mark.parametrize(
    ("case", "settings"),
    [
        ("mcp", {f"{PREFIX}API_URL": "http://app:8000/api/v1", ISSUER_URL: DECLARED_ISSUER}),
        ("undeclared", {f"{PREFIX}API_URL": "http://app:9000/api/v1", ISSUER_URL: "", CLIENT_SECRET: ""}),
    ],
    ids=["declared", "derived"],
)
def test_mcp_env_example_defaults_the_urls_to_the_spec(case, settings, tmp_path):
    example = _read_env(_bundle(case, tmp_path, port=9000) / "mcp.env.example")

    assert {name: example[name] for name in settings} == settings


def _resolved_services(bundle: Path, **settings: str) -> dict[str, dict]:
    generate_mcp(generate_ir(yaml.safe_load(SPEC.read_text()), SPEC.parent).ir, bundle / "mcp")
    shutil.copy(bundle / ".env.example", bundle / ".env")
    env = {**_read_env(bundle / "mcp.env.example"), ISSUER_URL: ISSUER, CLIENT_SECRET: "s3cr3t", **settings}
    (bundle / MCP_ENV).write_text("".join(f"{name}={value}\n" for name, value in env.items()))
    config = subprocess.run(
        ["docker", "compose", "config", "--format", "json"],
        cwd=bundle, env={"PATH": "/usr/bin:/bin"}, check=True, capture_output=True, text=True,
    )
    return json.loads(config.stdout)["services"]


@requires_docker
def test_compose_config_defaults_to_the_spec(tmp_path):
    environment = _resolved_services(_bundle("mcp", tmp_path))["mcp"]["environment"]

    assert environment[AUDIENCE] == "trustrisk"
    assert environment[f"{PREFIX}API_URL"] == "http://app:8000/api/v1"
    assert environment[ALLOW_WRITES] == "false"


@requires_docker
def test_compose_config_keeps_the_mcp_settings_out_of_the_backend(tmp_path):
    services = _resolved_services(_bundle("mcp", tmp_path))

    assert services["mcp"]["environment"][CLIENT_SECRET] == "s3cr3t"
    assert not [name for name in services["app"]["environment"] if name.startswith(PREFIX)]


@requires_docker
def test_mcp_env_overrides_the_spec_defaults(tmp_path):
    environment = _resolved_services(
        _bundle("mcp", tmp_path), **{AUDIENCE: "trustrisk-staging", ALLOW_WRITES: "true"}
    )["mcp"]["environment"]

    assert environment[AUDIENCE] == "trustrisk-staging"
    assert environment[ALLOW_WRITES] == "true"


def _render_mcp_env(bundle: Path, client_secret: str | None, **variables: str) -> subprocess.CompletedProcess:
    if client_secret is not None:
        (bundle / ".secrets").mkdir()
        (bundle / ".secrets" / CLIENT_SECRET).write_text(client_secret)
    template = bundle / "roles" / "app" / "templates" / "mcp.env.j2"
    return subprocess.run(
        [
            "ansible", "localhost", "--connection", "local", "--inventory", "localhost,",
            "--playbook-dir", str(bundle), "--module-name", "ansible.builtin.template",
            "--args", f"src={template} dest={bundle / MCP_ENV}", "--extra-vars", json.dumps(variables),
        ],
        capture_output=True, text=True,
    )


@requires_ansible
def test_playbook_renders_mcp_env_from_inventory_variables(tmp_path):
    bundle = _bundle("mcp", tmp_path)

    _render_mcp_env(bundle, "s3cr3t", **{ISSUER_URL: ISSUER, AUDIENCE: "trustrisk-staging"}).check_returncode()

    assert _read_env(bundle / MCP_ENV) == {
        **_read_env(bundle / "mcp.env.example"),
        AUDIENCE: "trustrisk-staging",
        ISSUER_URL: ISSUER,
        CLIENT_SECRET: "s3cr3t",
    }


@requires_ansible
def test_playbook_defaults_the_issuer_url_to_the_spec(tmp_path):
    bundle = _bundle("mcp", tmp_path)

    _render_mcp_env(bundle, "s3cr3t").check_returncode()

    assert _read_env(bundle / MCP_ENV)[ISSUER_URL] == DECLARED_ISSUER


@requires_ansible
@pytest.mark.parametrize(
    ("case", "client_secret", "variables"),
    [("mcp", None, {ISSUER_URL: ISSUER}), ("undeclared", "s3cr3t", {})],
    ids=["without the issued client secret", "without an issuer url"],
)
def test_playbook_fails_without_a_provider_setting(case, client_secret, variables, tmp_path):
    bundle = _bundle(case, tmp_path)

    assert _render_mcp_env(bundle, client_secret, **variables).returncode != 0
    assert not (bundle / MCP_ENV).exists()
