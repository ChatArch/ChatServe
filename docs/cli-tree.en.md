# CLI Tree

ChatServe uses `chatstyle.add_tree_option()` to generate its command tree from registered Click metadata. It does not maintain a package-local renderer.

## Full view

`chatserve --tree` preserves argument and option signatures:

```text
chatserve
├── --help  # Show this message and exit.
├── --version  # Show the version and exit.
├── --tree  # Print the registered CLI tree and exit.
├── --tree-brief  # Print the registered CLI tree without parameter signatures and exit.
└── hello [NAME] [--interactive]  # Print a greeting; text output only, with no persistent side effects.
```

## Brief view

`chatserve --tree-brief` preserves the same nodes and descriptions while omitting command signatures:

```text
chatserve
├── --help  # Show this message and exit.
├── --version  # Show the version and exit.
├── --tree  # Print the registered CLI tree and exit.
├── --tree-brief  # Print the registered CLI tree without parameter signatures and exit.
└── hello  # Print a greeting; text output only, with no persistent side effects.
```

## Leaf contract

| Leaf | Inputs | Output | Side effects and boundary |
| --- | --- | --- | --- |
| `chatserve hello [NAME]` | Optional name; recoverable prompting when omitted, disabled by `-I` | One text greeting | No files, network access, or sensitive values |
