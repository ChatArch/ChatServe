from click.testing import CliRunner

from chatserve import __version__
from chatserve.cli import main


def test_hello_command_accepts_explicit_name():
    result = CliRunner().invoke(main, ["hello", "ChatArch"])

    assert result.exit_code == 0
    assert "Hello, ChatArch!" in result.output


def test_version_option_reports_package_version():
    result = CliRunner().invoke(main, ["--version"])

    assert result.exit_code == 0, result.output
    assert result.output == f"chatserve, version {__version__}\n"


def test_help_lists_registered_commands_and_shared_tree_options():
    result = CliRunner().invoke(main, ["--help"])

    assert result.exit_code == 0, result.output
    assert "--version" in result.output
    assert "--tree" in result.output
    assert "--tree-brief" in result.output
    assert "hello" in result.output


def test_tree_options_render_registered_full_and_brief_surfaces():
    full = CliRunner().invoke(main, ["--tree"])
    brief = CliRunner().invoke(main, ["--tree-brief"])

    assert full.exit_code == 0, full.output
    assert brief.exit_code == 0, brief.output
    assert full.output == """chatserve
├── --help  # Show this message and exit.
├── --version  # Show the version and exit.
├── --tree  # Print the registered CLI tree and exit.
├── --tree-brief  # Print the registered CLI tree without parameter signatures and exit.
├── discover [--home HOME]  # List allowed node services and their task bindings.
├── hello [NAME] [--interactive]  # Print a greeting; text output only, with no persistent side effects.
├── preflight <TASK> [--home HOME]  # Check live deployment targets and recommend a host without making changes.
├── register <SPEC> [--apply] [--home HOME]  # Preview or save a JSON task definition from a file or stdin.
├── select <TASK> [--target TARGET] [--expected-host EXPECTED-HOST] [--home HOME]  # Recheck and select a stopped task's target without starting it.
├── status [--home HOME]  # Read registered service states as JSON.
└── web [--home HOME] [--port PORT]  # Serve the registered fleet console on loopback.
"""
    assert brief.output == """chatserve
├── --help  # Show this message and exit.
├── --version  # Show the version and exit.
├── --tree  # Print the registered CLI tree and exit.
├── --tree-brief  # Print the registered CLI tree without parameter signatures and exit.
├── discover  # List allowed node services and their task bindings.
├── hello  # Print a greeting; text output only, with no persistent side effects.
├── preflight  # Check live deployment targets and recommend a host without making changes.
├── register  # Preview or save a JSON task definition from a file or stdin.
├── select  # Recheck and select a stopped task's target without starting it.
├── status  # Read registered service states as JSON.
└── web  # Serve the registered fleet console on loopback.
"""
    assert full.output.splitlines().count("chatserve") == 1
    assert "[NAME]" not in brief.output
    assert "[--interactive]" not in brief.output


def test_tree_root_uses_public_console_command_in_module_mode():
    result = CliRunner().invoke(
        main,
        ["--tree"],
        prog_name="python -m chatserve.cli",
    )

    assert result.exit_code == 0, result.output
    assert result.output.splitlines()[0] == "chatserve"
    assert "python -m chatserve.cli" not in result.output
