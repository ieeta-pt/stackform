"""Generates an MCP server that serves every route of the generated REST API as a tool."""

from pathlib import Path

from yaml_api_generator.generators.backend.base import template_environment
from yaml_api_generator.generators.backend.context_builder import build_context
from yaml_api_generator.generators.backend.utils import write_runtime_modules
from yaml_api_generator.ir import IRDocument, IRMcp
from yaml_api_generator.server.common.context_builder import build_runtime_context

from .tools import derive_tools

_GENERATORS = Path(__file__).parent.parent
_TEMPLATES_DIR = Path(__file__).parent / "templates"
_IDP_AUTH = _GENERATORS / "backend" / "fastapi" / "static" / "idp_auth.py"
_RENDERED = ("server.py", "requirements.txt")


def generate_mcp(document: IRDocument, output_dir: Path) -> None:
    context = build_context(document)
    tools = derive_tools(context, build_runtime_context(document))
    mcp = document.mcp or IRMcp.for_api(document.api)
    env = template_environment(_TEMPLATES_DIR)
    output_dir.mkdir(parents=True, exist_ok=True)
    for name in _RENDERED:
        (output_dir / name).write_text(env.get_template(f"{name}.jinja").render(ctx=context, tools=tools, mcp=mcp))
    write_runtime_modules(output_dir, ["mcp_bridge"])
    if context.auth.has_idp_auth:
        (output_dir / "idp_auth.py").write_text(_IDP_AUTH.read_text())
