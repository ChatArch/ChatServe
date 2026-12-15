# CLI 树

ChatServe 使用 `chatstyle.add_tree_option()` 从实际注册的 Click 元数据生成命令树，不维护包内渲染器。

## 完整视图

`chatserve --tree` 保留参数和选项签名：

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

## 简明视图

`chatserve --tree-brief` 保留相同节点和说明，但省略命令签名：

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

## 叶命令契约

| 叶命令 | 输入 | 输出 | 副作用与边界 |
| --- | --- | --- | --- |
| `chatserve hello [NAME]` | 可选姓名；缺省时可交互补问，`-I` 禁止补问 | 一行文本问候 | 不写文件、不访问网络、不处理敏感值 |
| `chatserve status` | `--home` 可选，默认 ChatArch home | 读取节点状态并输出 JSON | 经 SSH 查询，初始化本地操作库，节点失败退出码 1 |
| `chatserve web` | `--home` 同上，`--port` 默认 8765 | 回环 Web 管理页 | 加载登记与身份，处理会话和授权操作 |

| `chatserve discover` | 可选 `--home` | 节点条目 JSON | 只读查询已授权服务 |
| `chatserve register SPEC` | 文件或 `-`，可选 `--apply` | 预览或回执 JSON | 仅明确写入时保存登记表、备份和审计 |
| `chatserve preflight TASK` | 已登记任务 ID | 预检 JSON | 实时检查，不占用资源 |
| `chatserve select TASK` | 必填 `--target` 和 `--expected-host` | 选址回执 JSON | 重新核实所有目标，仅保存部署位置 |
