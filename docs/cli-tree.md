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
└── hello [NAME] [--interactive]  # Print a greeting; text output only, with no persistent side effects.
```

## 简明视图

`chatserve --tree-brief` 保留相同节点和说明，但省略命令签名：

```text
chatserve
├── --help  # Show this message and exit.
├── --version  # Show the version and exit.
├── --tree  # Print the registered CLI tree and exit.
├── --tree-brief  # Print the registered CLI tree without parameter signatures and exit.
└── hello  # Print a greeting; text output only, with no persistent side effects.
```

## 叶命令契约

| 叶命令 | 输入 | 输出 | 副作用与边界 |
| --- | --- | --- | --- |
| `chatserve hello [NAME]` | 可选姓名；缺省时可交互补问，`-I` 禁止补问 | 一行文本问候 | 不写文件、不访问网络、不处理敏感值 |
