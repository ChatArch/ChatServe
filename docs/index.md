# ChatServe 文档

ChatServe 提供一个 Click 命令行入口和可复用的 Python 问候语函数。

## 命令行

```bash
chatserve --help
chatserve --version
chatserve --tree
chatserve --tree-brief
chatserve hello ChatArch
```

完整与简明的注册命令面、输入、输出和副作用边界见 [CLI 树](cli-tree.md)。

Python 调用：

```python
from chatserve.operations import format_greeting

message = format_greeting("ChatArch")
```

## 本地预览

```bash
pip install -e ".[docs]"
mkdocs serve
```

英文版可通过页面顶部的语言切换器打开。
