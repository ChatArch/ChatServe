# ChatServe Documentation

ChatServe provides a Click command-line entry point and a reusable Python greeting function.

## Command line

```bash
chatserve --help
chatserve --version
chatserve --tree
chatserve --tree-brief
chatserve hello ChatArch
```

See the [CLI tree](cli-tree.en.md) for the full and brief registered command surfaces, inputs, outputs, and side-effect boundary.

Python usage:

```python
from chatserve.operations import format_greeting

message = format_greeting("ChatArch")
```

## Local Preview

```bash
pip install -e ".[docs]"
mkdocs serve
```

Use the language switcher at the top of the page for the Chinese version.
