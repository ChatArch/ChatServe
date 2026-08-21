"""CLI entrypoint for chatserve."""

import click
from chatstyle import (
    CommandField,
    CommandSchema,
    add_interactive_option,
    add_tree_option,
    render_success,
    resolve_command_inputs,
)

from chatserve import __version__
from chatserve.operations import format_greeting


HELLO_SCHEMA = CommandSchema(
    name="hello",
    fields=(CommandField("name", prompt="name", required=True),),
)


@click.group(name="chatserve")
@click.version_option(__version__, prog_name="chatserve")
@add_tree_option(renderer_options={"root_name": "chatserve"})
def main() -> None:
    """chatserve command line interface."""


@main.command()
@click.argument("name", required=False)
@add_interactive_option
def hello(name: str | None, interactive: bool | None) -> None:
    """Print a greeting; text output only, with no persistent side effects."""

    values = resolve_command_inputs(
        schema=HELLO_SCHEMA,
        provided={"name": name},
        interactive=interactive,
        usage="Usage: chatserve hello [NAME]",
    )
    render_success(format_greeting(str(values["name"])))


if __name__ == "__main__":
    main()
