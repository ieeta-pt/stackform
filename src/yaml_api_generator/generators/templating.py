"""The Jinja environment every code generator renders through."""

from pathlib import Path

from jinja2 import ChoiceLoader, Environment, FileSystemLoader, StrictUndefined

from yaml_api_generator.generators.runtime_literals import constructor_names, py_constructor


def template_environment(*template_dirs: Path) -> Environment:
    """Build the Jinja environment for templates found in ``template_dirs``, first match wins.

    StrictUndefined is what keeps a missing context key from reaching the
    emitted source: the default undefined renders through repr() as the bare
    token Undefined, which is valid Python syntax and therefore survives every
    syntax-level check the generated project is put through.
    """
    env = Environment(
        loader=ChoiceLoader([FileSystemLoader(str(d)) for d in template_dirs]),
        keep_trailing_newline=True,
        trim_blocks=True,
        lstrip_blocks=True,
        undefined=StrictUndefined,
    )
    env.filters["py_constructor"] = py_constructor
    env.filters["constructor_names"] = constructor_names
    return env
