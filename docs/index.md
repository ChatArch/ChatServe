# ChatServe

## 服务任务

一个任务可以在多个预先登记的节点上运行。页面上的操作取决于控制器和节点两处的授权。选择一张卡片即可查看近期日志或请求启动、停止、重启。切换服务器时，所有登记目标都需要确认已停止。切换结果保存在控制器上，需要再次手动启动。共享权重可以复用，解释器、端口、启动参数、GPU 选择和客户端路由仍由各部署维护。

## 服务器

`/servers` 只读展示同机 ChatGlance 已发布的 `glance/data/server-status.json`。失联机器会保留上次成功时间。页面刷新不会触发采集，任何启停操作都由节点重新检查。没有快照时，任务页仍能工作。

点击服务器卡片上的硬盘数量，查看硬盘型号、总线、容量、通电时间、逻辑卷与挂载目录。可搜索型号、设备名和路径。卡片上的总容量按 `lsblk` 中名称唯一的 `disk` 统计。分区、逻辑卷和网络挂载不计入整盘容量。实际可用空间请看「挂载目录」，其中列出挂载点、设备或 NFS 来源、文件系统、容量和使用率。「块设备」保留未挂载的设备和分区。

当 `getdevices` 缺少容量时，页面优先使用同名块设备的字节数。无法确认的数据以短横线显示。服务器离线时，历史硬件数据会标明最后成功时间。

## 安装与登记

使用 Python 3.10+、OpenSSH 与独立的 ChatArch home。使用 `pip install chatserve` 安装正式版，或在源码目录运行 `pip install .`。在以下示例中，控制器与节点各自使用自己的 `$CHATARCH_HOME`，默认 `~/.chatarch`。

1. 在 Linux 节点以服务所属用户安装同版包或将发行物内的 `chatserve/node.py` 放到 `chatserve/node.py`。此文件只需要 Python 标准库。建立仅该用户可写的 `chatserve/services.json`。
2. 给控制器生成每节点独立 SSH 密钥，将私钥限制为本人可读，放在控制器的 `chatserve/keys/`。在节点的 authorized_keys 上限制来源，用 `restrict` 和固定命令 `/usr/bin/python3 -I -B /absolute/path/to/node.py`，核对主机指纹。禁止通用终端与端口转发。
3. 控制器在 `chatserve/nodes.json` 只登记批准的服务与操作。示例仅允许查看日志。测试无业务影响的目标通过后，两端才同时增加所需的 `start`、`stop`、`restart`。部署目标不能复用相同的节点与服务 ID 组合。
4. 通过 ChatEnv 的 ChatServe 配置设置 `CHATSERVE_USERNAME`、`CHATSERVE_PASSWORD_HASH`（bcrypt）和 `CHATSERVE_ORIGINS`（可信 HTTPS 来源，以逗号分隔）。使用原有 ChatGlance 的单个管理员时可运行 `pip install "chatserve[glance]"` 并将 `CHATSERVE_AUTH` 设为 `glance`，用户名必须唯一匹配。默认认证模式为 `bcrypt`。服务启动时加载认证配置。进程变量优先于所选 home 的活动 profile；切换账号或轮换凭据后需重启控制器。
5. 运行下方命令，检查部署日志和页面。Web 仅监听回环，反向代理必须传入与浏览器来源一致的 Host。关闭访问日志中的敏感字段，避免把命令行、原始请求与凭据写入业务日志。日志限制行数并过滤常见敏感内容，仍仅面向授权运维人员。

节点登记示例

```json
{"services":[{"id":"worker","name":"Demo","manager":"systemd-user","unit":"demo.service","actions":["logs"]}]}
```

控制器示例

```json
{
  "nodes":{"edge":{"host":"node.example.org","user":"operator","port":22,"key":"edge"}},
  "tasks":{"example":{"name":"Demo","default":"edge","actions":["logs"],
    "targets":{"edge":{"node":"edge","id":"worker"}}}}
}
```

```bash
chatserve --tree
chatserve --tree-brief
chatserve status
chatserve web --port 8765
```

## 服务适配与安全

- systemd 用户单元使用 systemctl 与 journalctl。tmux 适配需要登记 session、pane_command、launcher、arg、log、port 和可选 cleanup，脚本与日志使用绝对路径。仅支持受信脚本，单会话单面板。停止时验证归属并发送中断，不自动强杀。
- 需要显卡时配置 `gpus` 数字列表。模型可登记 `port`、`probe: vllm` 与 `model`，语音使用 `probe: voice` 与 `provider`。不确定卡位、实例身份或队列时限制操作。通用单元只提供进程级语义，业务排空需要服务配合。
- 自定义节点可实现同一单行 JSON 协议。节点接收 action（list、logs、start、stop、restart）、服务 id 与写操作 request_id，返回 ok 及 services、logs、message 或 error。节点负责权限、超时、去重、脱敏与业务检查。写请求不自动重试。
- 使用单进程控制器。操作记录与部署选择位于 `chatserve/operations.sqlite3`，会话独立位于 `tokens/ChatServe/`。提交成功后仍须核对状态。保护这些私有文件，不要加入源码库。

## Glance 工作台

独立站保留 `/` 服务任务和 `/servers` 服务器两页。工作台在同一个 Python 环境中安装 ChatServe、ChatGlance，使用相同的 ChatArch home，将 `CHATSERVE_AUTH` 设为 `glance`。独立站需先初始化 `chatserve/operations.sqlite3`，工作台只读打开该文件。任务状态和日志调用已登记节点，运行账户需要现有的 SSH 密钥和已核验的主机指纹。工作台不加载独立站会话。

每个可信来源使用自己的 ChatLogin `FastAPIAuth`，在主应用注册带登录页的 `/auth` 路由，再挂载子应用。

```python
from chatserve.integration import create_module

app.mount("/server", create_module(home=home, auth=auth))
```

`/server/` 展示资源，`/server/tasks` 展示任务和日志。页面与数据 API 都校验 `principal.role` 为 `Role.ADMIN` 且 `principal.user_id` 匹配单个操作员。工作台首页也应先通过上述权限检查，可用 `operator_for(home)` 读取操作员 ID。`CHATSERVE_ORIGINS` 中只有一个与主站主机名共享首段之后域名的 HTTPS 来源时，任务页提供对应的独立管理入口。挂载应用不注册写接口。独立站的写操作通过本机 `chatserve/operations.lock` 文件互斥。

## Python 接口

```python
from chatenv import get_paths
from chatserve.fleet import Fleet
from chatserve.snapshot import load_servers

home = get_paths().home_dir
services = Fleet.load(home).statuses()
servers = load_servers(home / "glance/data/server-status.json")
```

详见 [CLI 树](cli-tree.md)。

## 注册服务与部署预检

节点管理员先配置受限 SSH、工作单元和 `services.json`，控制器只需要可信的 `nodes` 和空的 `"tasks": {}` 就能开始。独立管理站的「注册服务」列出尚未绑定的条目。可新建任务或追加目标，预览后确认。变更会备份到同目录的 `nodes.json.<UUID>.bak` 并记录审计。当前控制器自动重新加载清单。只读工作台不提供这组接口。

例如两个节点均已授权 `worker` 的启动、停止和日志。将以下内容保存到私有目录的 `worker.json`。`targets` 的键是部署别名，同一节点上的不同实例可以各用一个别名。

```json
{
  "id": "inference", "name": "Inference", "default": "east",
  "actions": ["start", "stop", "logs"],
  "targets": {
    "east": {"node": "east", "id": "worker", "priority": 20, "route": "verified"},
    "west": {"node": "west", "id": "worker", "priority": 40, "route": "local"}
  }
}
```

```bash
chatserve discover
chatserve register worker.json
chatserve register worker.json --apply
chatserve preflight inference
chatserve select inference --expected-host east --target west
```

- 追加目标只传 `{"id":"inference","extend":true,"targets":{"north":{"node":"north","id":"worker"}}}`。新增的备用实例必须停机。不能改写已有绑定，不能通过表单指定命令、密钥或机器地址。新旧适配器分别依据声明权限与当前可用动作限制注册。
- 预检通过节点实时查询核对所有副本。运行、过渡、异常或失联时暂停推荐。目标须已停且允许启动。GPU 任务不自动推荐未声明卡位或缺少可启动性检查的实例。优先选择已核实入口，再按优先级升序（0–100，默认 50）、单卡最少可用显存降序、当前目标和别名排序。
- `route` 是管理员声明。`verified` 表示已核实客户端入口，`local` 表示仅本机访问，默认 `unknown` 表示待确认。预检不发业务请求、不占卡。返回的 `recommended` 可为空。选择只更新位置，写入前重查，之后需要单独启动并验证访问路径。没有自动迁移正在运行的服务。
- 在每个 Linux 节点使用 0.3.0 的适配器，在单项服务中按需增加以下字段。路径须为绝对路径，文件须可读、程序须可执行、目录须可读且能进入。显存下限针对所选每张卡的总容量。启动和重启会重复检查。检查不安装依赖、不执行探测脚本、不读取文件内容。未声明的依赖和旧节点缺少的检查结果需要另行核实。

```json
{
  "gpus": [0],
  "requirements": {
    "files": ["/srv/models/example/config.json"],
    "executables": ["/home/operator/.chatarch/venvs/example/bin/python"],
    "directories": ["/srv/models/example"],
    "min_gpu_memory_mib": 16384
  }
}
```
