"""CLI entrypoint for chatserve."""

from pathlib import Path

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


@main.command()
@click.option("--home", type=click.Path(file_okay=False, path_type=Path))
@click.option("--port", type=click.IntRange(1, 65535), default=8765, show_default=True)
def web(home, port):
    """Serve the registered fleet console on loopback."""
    import uvicorn
    from .config import read_config
    from .web import create_app
    try:
        app = create_app(**read_config(home))
    except (ValueError, OSError, KeyError, ImportError) as exc:
        raise click.ClickException("Check ChatEnv, registry and installed dependencies.") from exc
    uvicorn.run(app, host="127.0.0.1", port=port, proxy_headers=False, access_log=False)


@main.command("status")
@click.option("--home", type=click.Path(file_okay=False, path_type=Path))
def status(home):
    """Read registered service states as JSON."""
    import json
    from chatenv import get_paths
    from .fleet import Fleet
    view = Fleet.load(get_paths(home).home_dir).statuses()
    click.echo(json.dumps(view, ensure_ascii=False))
    if view["errors"]:
        raise click.exceptions.Exit(1)


if __name__ == "__main__":
    main()
