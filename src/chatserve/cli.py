"""CLI entrypoint for chatserve."""

from pathlib import Path
import json
import sqlite3
import uuid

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
    from chatenv import get_paths
    from .fleet import Fleet
    view = Fleet.load(get_paths(home).home_dir).statuses()
    click.echo(json.dumps(view, ensure_ascii=False))
    if view["errors"]:
        raise click.exceptions.Exit(1)


def _run(home, operation, *, write=False):
    from chatenv import get_paths
    from .fleet import Fleet, Refused
    try:
        fleet = Fleet.load(get_paths(home).home_dir, read_only=not write)
        result = operation(fleet)
    except Refused as exc:
        raise click.ClickException(str(exc)) from exc
    except (OSError, ValueError, TypeError, KeyError, sqlite3.Error) as exc:
        raise click.ClickException("Check the task specification, private registry and controller state.") from exc
    click.echo(json.dumps(result, ensure_ascii=False))
    if result.get("errors"):
        raise click.exceptions.Exit(1)


@main.command()
@click.option("--home", type=click.Path(file_okay=False, path_type=Path))
def discover(home):
    """List allowed node services and their task bindings."""
    from .registration import discover as inventory
    _run(home, inventory)


@main.command()
@click.argument("spec", type=click.File("rb"))
@click.option("--apply", is_flag=True, help="Commit a validated registration. Default: preview only.")
@click.option("--home", type=click.Path(file_okay=False, path_type=Path))
def register(spec, apply, home):
    """Preview or save a JSON task definition from a file or stdin."""
    from .registration import loads_unique, register as save
    raw = spec.read(65537)
    if len(raw) > 65536:
        raise click.ClickException("The JSON specification exceeds 64 KiB.")
    _run(home, lambda f: save(f, loads_unique(raw), apply=apply), write=apply)


@main.command()
@click.argument("task")
@click.option("--home", type=click.Path(file_okay=False, path_type=Path))
def preflight(task, home):
    """Check live deployment targets and recommend a host without making changes."""
    _run(home, lambda f: f.preflight(task))


@main.command()
@click.argument("task")
@click.option("--target", required=True, help="Target name returned by preflight.")
@click.option("--expected-host", required=True, help="Current target returned by preflight.")
@click.option("--home", type=click.Path(file_okay=False, path_type=Path))
def select(task, target, expected_host, home):
    """Recheck and select a stopped task's target without starting it."""
    _run(home, lambda f: f.invoke(task, "target", actor="cli", host=target,
                                  expected_host=expected_host, request_id=str(uuid.uuid4())), write=True)


if __name__ == "__main__":
    main()
