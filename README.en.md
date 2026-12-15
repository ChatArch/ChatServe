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

ChatServe manages registered services with task cards, log views, lifecycle controls, placement changes for stopped tasks and a dashboard for disks, mounted filesystems, block devices, GPUs and system metrics from ChatGlance snapshots.

[Configuration and Web setup](docs/index.en.md) · [CLI tree](docs/cli-tree.en.md)

Use `chatserve.integration.create_module` to mount a read-only dashboard at `/server/` in Glance. Only the configured operator with an admin session can open it. Keep lifecycle and placement actions on the standalone controller.

Install ChatServe from PyPI. To reuse a ChatGlance account, run `pip install "chatserve[glance]"` in the same Python environment. Register nodes, verify them with `chatserve status`, then run `chatserve web`.

On the standalone console, use **Register service** to bind a task to one or more approved node services. **Deployment preflight** compares current GPU availability, prerequisites and route declarations. Review the recommendation before saving a new target. Selection never starts a service or switches traffic. See [registration and placement](docs/index.en.md) for the JSON contract.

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
node --test tests/code-tests/storage.test.mjs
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
├── discover [--home HOME]  # List allowed node services and their task bindings.
├── hello [NAME] [--interactive]  # Print a greeting; text output only, with no persistent side effects.
├── preflight <TASK> [--home HOME]  # Check live deployment targets and recommend a host without making changes.
├── register <SPEC> [--apply] [--home HOME]  # Preview or save a JSON task definition from a file or stdin.
├── select <TASK> [--target TARGET] [--expected-host EXPECTED-HOST] [--home HOME]  # Recheck and select a stopped task's target without starting it.
├── status [--home HOME]  # Read registered service states as JSON.
└── web [--home HOME] [--port PORT]  # Serve the registered fleet console on loopback.
```

`--tree-brief` preserves the nodes and descriptions while omitting argument signatures. See the [CLI tree documentation](docs/cli-tree.en.md) for both views.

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
