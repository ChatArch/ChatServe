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
    assert full.output == (
        "chatserve\n"
        "├── --help  # Show this message and exit.\n"
        "├── --version  # Show the version and exit.\n"
        "├── --tree  # Print the registered CLI tree and exit.\n"
        "├── --tree-brief  # Print the registered CLI tree without parameter signatures and exit.\n"
        "└── hello [NAME] [--interactive]  # Print a greeting; text output only, with no persistent side effects.\n"
    )
    assert brief.output == (
        "chatserve\n"
        "├── --help  # Show this message and exit.\n"
        "├── --version  # Show the version and exit.\n"
        "├── --tree  # Print the registered CLI tree and exit.\n"
        "├── --tree-brief  # Print the registered CLI tree without parameter signatures and exit.\n"
        "└── hello  # Print a greeting; text output only, with no persistent side effects.\n"
    )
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
