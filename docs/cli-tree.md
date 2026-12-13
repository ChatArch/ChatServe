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
├── hello [NAME] [--interactive]  # Print a greeting; text output only, with no persistent side effects.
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
├── hello  # Print a greeting; text output only, with no persistent side effects.
├── status  # Read registered service states as JSON.
└── web  # Serve the registered fleet console on loopback.
```

## 叶命令契约

| 叶命令 | 输入 | 输出 | 副作用与边界 |
| --- | --- | --- | --- |
| `chatserve hello [NAME]` | 可选姓名；缺省时可交互补问，`-I` 禁止补问 | 一行文本问候 | 不写文件、不访问网络、不处理敏感值 |
| `chatserve status` | `--home` 可选，默认 ChatArch home | 读取节点状态并输出 JSON | 经 SSH 查询，初始化本地操作库，节点失败退出码 1 |
| `chatserve web` | `--home` 同上，`--port` 默认 8765 | 回环 Web 管理页 | 加载登记与身份，处理会话和授权操作 |
