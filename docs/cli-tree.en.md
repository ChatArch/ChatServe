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
├── discover [--home HOME]  # List allowed node services and their task bindings.
├── hello [NAME] [--interactive]  # Print a greeting; text output only, with no persistent side effects.
├── preflight <TASK> [--home HOME]  # Check live deployment targets and recommend a host without making changes.
├── register <SPEC> [--apply] [--home HOME]  # Preview or save a JSON task definition from a file or stdin.
├── select <TASK> [--target TARGET] [--expected-host EXPECTED-HOST] [--home HOME]  # Recheck and select a stopped task's target without starting it.
├── status [--home HOME]  # Read registered service states as JSON.
└── web [--home HOME] [--port PORT]  # Serve the registered fleet console on loopback.
```

## Brief view

`chatserve --tree-brief` preserves the same nodes and descriptions while omitting command signatures:

```text
chatserve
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
```

## Leaf contract

| Leaf | Inputs | Output | Side effects and boundary |
| --- | --- | --- | --- |
| `chatserve hello [NAME]` | Optional name; recoverable prompting when omitted, disabled by `-I` | One text greeting | No files, network access, or sensitive values |
| `chatserve status` | Optional `--home`, defaults to ChatArch home | JSON service states | Queries nodes over SSH and initializes local audit storage. Exit 1 on node failure |
| `chatserve web` | Optional `--home`, `--port` defaults to 8765 | Loopback console | Loads registrations and handles sessions and authorized operations |

| `chatserve discover` | Optional `--home` | JSON inventory | Reads authorized node entries over SSH |
| `chatserve register SPEC` | File or `-`, optional `--apply` | JSON preview or receipt | Only apply writes the registry, a backup and audit |
| `chatserve preflight TASK` | Registered ID | JSON report | Lists live candidates without reserving resources |
| `chatserve select TASK` | Required `--target` and `--expected-host` | JSON receipt | Checks all copies again and saves placement only |
