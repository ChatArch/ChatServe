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

ChatServe 用任务卡片管理已登记的多机服务。支持查看日志、启动、停止、重启、切换已停止任务的部署目标，并从 ChatGlance 快照展示各服务器的硬盘、挂载目录、块设备、GPU 和系统信息。

[配置节点、账号与 Web](docs/index.md) · [CLI 树](docs/cli-tree.md)

个人工作台可以用 `chatserve.integration.create_module` 将只读页面接入 `/server/`。主站会话需同时满足管理员角色和已登记的唯一操作员账号。独立站保留启停、重启和切换部署权限。

从 PyPI 安装 ChatServe。复用 ChatGlance 账号时，请在同一个 Python 环境中执行 `pip install "chatserve[glance]"`。先登记节点，再用 `chatserve status` 核对，最后运行 `chatserve web`。

独立管理页的**注册服务**可将多个节点已授权的实例绑定到同一任务。打开**部署预检**，比较实时 GPU、环境依赖和调用入口，核对建议后再保存目标。选址不会启动服务或切换流量。详见[登记与选机示例](docs/index.md)。

## 快速开始

```bash
pip install chatserve
chatserve --version
chatserve --tree
chatserve --tree-brief
chatserve hello ChatArch
```

开发检验：

```bash
pip install -e ".[dev,docs]"
python -m pytest -q
node --test tests/code-tests/storage.test.mjs
python -m build
mkdocs build --strict
```

## CLI 树

ChatServe 使用 `chatstyle.add_tree_option()` 从真实注册的 Click 命令生成完整和简明视图：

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

`--tree-brief` 保留相同节点和说明，但省略参数签名。完整的两个视图见[命令树文档](docs/cli-tree.md)。

## CLI 规范

- 公共根命令固定为 `chatserve`，并暴露 `--version`、`--tree` 和 `--tree-brief`。
- Click 命令树由 `chatstyle>=0.2.0,<0.3.0` 的注册表渲染器生成，不维护包内树渲染器。
- `hello` 使用 `CommandSchema`、`add_interactive_option()` 与 `resolve_command_inputs()`；`-I` 可禁用缺参提示。
- 问候语生成逻辑可通过 `chatserve.operations.format_greeting()` 直接复用。

## 目录结构

- `src/`：包源码
- `tests/code-tests/`：代码测试和历史测试迁移
- `tests/cli-tests/`：真实 CLI 测试，doc-first
- `tests/mock-cli-tests/`：mock/fake CLI 测试，doc-first
- `docs/`：长期维护文档，由 mkdocs 构建

## 开发说明

扩展脚手架前，先阅读 `DEVELOP.md` 和 `AGENTS.md`。
