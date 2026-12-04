"""The mcp build target: a restmcp server package generated from a TrustRisk-like spec."""

import json
import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest
import yaml
from click.testing import CliRunner

from tests.conftest import FIXTURES_DIR, VALID_DIR
from yaml_api_generator.cli import cli
from yaml_api_generator.generators.mcp.constants import RESTMCP_REQUIREMENT
from yaml_api_generator.generators.mcp.generator import generate_mcp
from yaml_api_generator.parsers.yaml_parser import generate_ir

SPEC = FIXTURES_DIR / "mcp" / "trustrisk.yaml"
SNAPSHOTS = Path(__file__).parents[1] / "snapshots" / "mcp"
UPDATE_SNAPSHOTS = "STACKFORM_UPDATE_SNAPSHOTS"
READ_TOOLS = {
    "list_organizations",
    "get_organizations",
    "list_risks",
    "get_risks",
    "list_assets",
    "get_assets",
    "list_security_controls",
    "whoami",
}


def _minimal(spec):
    for key in ("extend", "api", "issuer"):
        del spec["mcp"][key]
    spec["mcp"]["writes"] = False


CASES = {"extended": lambda spec: None, "minimal": _minimal}

EXPECTED_TOOLS = {
    "extended": READ_TOOLS
    | {"bulk_update_risks", "bulk_delete_risks", "bulk_create_assets", "list_methodologies", "risk_matrix"},
    "minimal": READ_TOOLS,
}

BLOCK_URLS = ["http://app:8000/api/v1", "https://auth.trustiant.example/realms/trustiant"]
ENV_URLS = ["http://localhost:8000/api/v1", "https://auth.example.com/realms/trustiant"]
URL_ENV = dict(zip(("TRUSTRISK_MCP_API_URL", "TRUSTRISK_MCP_ISSUER_URL"), ENV_URLS))
RUNTIME_ENV = {"extended": {}, "minimal": URL_ENV}

LIST_TOOLS = """
import asyncio, json
from restmcp import build_server
from trustrisk_mcp.product import PRODUCT
from trustrisk_mcp.settings import Settings

server = build_server(PRODUCT, Settings())
print(json.dumps(sorted(tool.name for tool in asyncio.run(server.list_tools()))))
"""

SETTINGS_URLS = """
import json
from trustrisk_mcp.settings import Settings

settings = Settings()
print(json.dumps([str(settings.api_url), str(settings.issuer_url)]))
"""


def _build(case: str, output: Path) -> Path:
    spec = yaml.safe_load(SPEC.read_text())
    CASES[case](spec)
    generate_mcp(generate_ir(spec, SPEC.parent).ir, output)
    return output


def _run(output: Path, script: str, env: dict[str, str]):
    """JSON printed by ``script`` run against the generated package under ``env``."""
    env = os.environ | {
        "PYTHONPATH": str(output / "src"),
        "TRUSTRISK_MCP_CLIENT_SECRET": "secret",
        "TRUSTRISK_MCP_ALLOW_WRITES": "true",
    } | env
    ran = subprocess.run(
        [sys.executable, "-c", script], env=env, cwd=output.parent, check=True, capture_output=True, text=True
    )
    return json.loads(ran.stdout)


def _tree(root: Path) -> dict[str, str]:
    return {
        path.relative_to(root).as_posix(): path.read_text()
        for path in sorted(root.rglob("*"))
        if path.is_file() and "__pycache__" not in path.parts
    }


@pytest.mark.parametrize("case", CASES)
def test_output_matches_the_snapshot(case, tmp_path):
    output = _build(case, tmp_path / "mcp")
    snapshot = SNAPSHOTS / case
    if os.environ.get(UPDATE_SNAPSHOTS):
        shutil.copytree(output, snapshot, dirs_exist_ok=True)

    assert _tree(output) == _tree(snapshot)


def test_rebuilding_into_the_same_directory_is_stable(tmp_path):
    first = _tree(_build("extended", tmp_path / "mcp"))

    assert _tree(_build("extended", tmp_path / "mcp")) == first


@pytest.mark.parametrize("case", CASES)
def test_generated_package_serves_the_derived_tools_on_restmcp(case, tmp_path):
    output = _build(case, tmp_path / "mcp")

    assert set(_run(output, LIST_TOOLS, RUNTIME_ENV[case])) == EXPECTED_TOOLS[case]


@pytest.mark.parametrize(("env", "expected"), [({}, BLOCK_URLS), (URL_ENV, ENV_URLS)], ids=["block", "environment"])
def test_block_urls_are_settings_defaults_the_environment_overrides(env, expected, tmp_path):
    assert _run(_build("extended", tmp_path / "mcp"), SETTINGS_URLS, env) == expected


def test_build_all_writes_the_server_next_to_the_backend(tmp_path):
    result = CliRunner().invoke(cli, ["build", str(SPEC), "all", "-o", str(tmp_path)])

    assert result.exit_code == 0, result.output
    assert "MCP server generated" in result.output
    assert (tmp_path / "backend").is_dir()
    assert (tmp_path / "mcp" / "src" / "trustrisk_mcp" / "trustrisk_ext" / "__init__.py").is_file()
    assert not (tmp_path / "backend" / "trustrisk_ext").exists()
    assert "cachetools" not in (tmp_path / "backend" / "requirements.txt").read_text()


def test_build_mcp_without_an_mcp_block_fails(tmp_path):
    result = CliRunner().invoke(cli, ["build", str(VALID_DIR / "basic-crud.yaml"), "mcp", "-o", str(tmp_path), "--json"])

    assert result.exit_code != 0
    assert [error["code"] for error in json.loads(result.stderr)] == ["MCP_NOT_DECLARED"]
    assert not (tmp_path / "mcp").exists()


def test_tests_resolve_restmcp_from_the_generated_pin():
    pyproject = tomllib.loads((Path(__file__).parents[2] / "pyproject.toml").read_text())

    assert RESTMCP_REQUIREMENT in pyproject["dependency-groups"]["dev"]
