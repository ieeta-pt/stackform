"""The MCP server of a spec: a data module of restmcp resources and the files that package and run it."""

import json
from pathlib import Path

from yaml_api_generator.generators.mcp.constants import RESTMCP_REQUIREMENT
from yaml_api_generator.generators.mcp.resource_builder import McpResourceBuilder
from yaml_api_generator.generators.templating import template_environment
from yaml_api_generator.generators.vendoring import clear_vendored, vendor_packages
from yaml_api_generator.ir import IRDocument
from yaml_api_generator.parsers.errors import ConfigError, ConfigErrors

_TEMPLATES = Path(__file__).parent / "templates"
_PROJECT_FILES = ("pyproject.toml", "Dockerfile", ".dockerignore")
_PACKAGE_MODULES = ("__init__.py", "product.py", "settings.py", "__main__.py")


def generate_mcp(document: IRDocument, output_dir: Path) -> None:
    """Write the ``<name>-mcp`` project of the spec's ``mcp`` block, with its ``extend`` package vendored."""
    mcp = document.mcp
    if mcp is None:
        raise ConfigErrors([ConfigError(
            code="MCP_NOT_DECLARED",
            message="The spec declares no mcp block to build a server from",
            path="mcp",
            hint="Declare a root mcp block, or build another target",
        )])
    package = f"{mcp.name}_mcp"
    package_dir = output_dir / "src" / package
    extend = tuple(vi for vi in document.vendored_imports if vi.alias == mcp.extend)
    builder = McpResourceBuilder(document.api.prefix, mcp.writes)
    env = template_environment(_TEMPLATES)
    env.filters["toml_string"] = json.dumps
    env.globals.update(
        mcp=mcp,
        package=package,
        extend=next(iter(extend), None),
        resources=tuple(map(builder.build, mcp.tools)),
        requirements=(RESTMCP_REQUIREMENT, *(requirement for vi in extend for requirement in vi.requires)),
    )

    package_dir.mkdir(parents=True, exist_ok=True)
    clear_vendored(extend, package_dir)
    for name in _PROJECT_FILES:
        (output_dir / name).write_text(env.get_template(f"{name}.jinja").render())
    for name in _PACKAGE_MODULES:
        (package_dir / name).write_text(env.get_template(f"package/{name}.jinja").render())
    vendor_packages(extend, package_dir)
