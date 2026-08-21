<div align="center">
    <a href="https://pypi.python.org/pypi/chatserve">
        <img src="https://img.shields.io/pypi/v/chatserve.svg" alt="PyPI version" />
    </a>
    <a href="https://github.com/ChatArch/ChatServe/actions/workflows/ci.yml">
        <img src="https://github.com/ChatArch/ChatServe/actions/workflows/ci.yml/badge.svg" alt="Tests" />
    </a>
    <a href="https://arch.gh.wzhecnu.cn/ChatServe/">
        <img src="https://img.shields.io/badge/docs-mkdocs-blue.svg" alt="Documentation" />
    </a>
</div>

<div align="center">

[English](README.en.md) | [简体中文](README.md)
</div>

# ChatServe

ChatServe command-line package.

## Quick Start

```bash
pip install chatserve
chatserve --version
chatserve --tree
chatserve --tree-brief
chatserve hello ChatArch
```

Development gates:

```bash
pip install -e ".[dev,docs]"
python -m pytest -q
python -m build
mkdocs build --strict
```

## CLI Tree

ChatServe uses `chatstyle.add_tree_option()` to render full and brief views from the registered Click commands:

```text
chatserve
├── --help  # Show this message and exit.
├── --version  # Show the version and exit.
├── --tree  # Print the registered CLI tree and exit.
├── --tree-brief  # Print the registered CLI tree without parameter signatures and exit.
└── hello [NAME] [--interactive]  # Print a greeting; text output only, with no persistent side effects.
```

`--tree-brief` preserves the nodes and descriptions while omitting the `hello` signature. See the [CLI tree documentation](docs/cli-tree.en.md) for both views.

## CLI Contract

- The public root is explicitly named `chatserve` and exposes `--version`, `--tree`, and `--tree-brief`.
- The registered renderer from `chatstyle>=0.2.0,<0.3.0` owns the Click command tree; this package has no local tree renderer.
- `hello` uses `CommandSchema`, `add_interactive_option()`, and `resolve_command_inputs()`; `-I` disables prompting for a missing argument.
- Greeting generation is reusable through `chatserve.operations.format_greeting()`.

## Layout

- `src/`: package source code
- `tests/code-tests/`: code tests and migrated historical tests
- `tests/cli-tests/`: real CLI tests, doc-first
- `tests/mock-cli-tests/`: mock/fake CLI tests, doc-first
- `docs/`: long-lived project docs built by mkdocs

## Development Notes

See `DEVELOP.md` and `AGENTS.md` before expanding the scaffold.
