# 只读实例复用对照

目标是检查同一专服会话中两种注册表查询是否随顺序和重复次数改变。使用三份全新、独占、默认禁写的实例，分别运行 `warm`、`cold-A` 和 `cold-B`。可以依次启动，三个目录必须不同。相同实例重启无法充当冷对照。

| 计划 | 实际顺序 | 观测对象 |
|---|---|---|
| warm | AB、BA、AB | 每个字母都是独立的 SDK 任务，共六次 |
| cold-A | A | 单次 `discover kind=mods`，首页最多八项 |
| cold-B | B | 单次 `discover kind=fields namespace=world`，首页最多八项 |

B 只读取字段名，不执行列出的世界动作。两种查询固定为 `observer / server_actor`，不接受外部场景。即使某动作标记为观察，也不允许角色状态、库存、区块、蓝图、机器、配方或适配器请求。写入场景仍缺少跨任务清理证据。

## 最短实测

已有独占、空队列且 READY 的只读 MTB 专服时，在源码根目录执行下面一条命令即可。参数为实例根目录。无需场景文件，标准输出为单行 JSON。

```sh
python -B tools/warm.py run runtime/registry-warm
```

完整对照需要三次独立启动。遵循现有授权、EULA 与重任务锁约定。以下以 Forge 为例，预先设置官方整合包路径 `PACK`、本次主模组路径 `JAR` 和兼容的 Java 路径 `JAVA`。只在已接受 EULA 的环境使用相应参数。不加 `--allow-writes` 或 `--writes`。不要同时运行 lab、MCP 或客户端。

在终端一执行以下命令，三轮将 `PLAN` 依次设为 `warm`、`cold-A`、`cold-B`。上一轮确认正常停服后再准备下一轮。

```sh
PLAN=warm
python -B tools/instance.py init "runtime/registry-$PLAN" --pack "$PACK" --profile forge --jar "$JAR" --eula-accepted
python -B tools/instance.py serve "runtime/registry-$PLAN" --java "$JAVA"
```

终端二使用同一轮的计划名。等当前会话的 `mtb/status.json` 显示 READY 后运行。即使诊断异常也要按监管流程停服并检查 `clean`。

```sh
PLAN=warm
python -B tools/warm.py run "runtime/registry-$PLAN" --plan "$PLAN" > "runtime/registry-$PLAN.json"
python -B tools/instance.py stop "runtime/registry-$PLAN"
```

三轮结束后离线比较。输入为 UTF-8 无 BOM 的三个原始 JSON 回执，顺序固定。Windows PowerShell 5 的输出重定向会改变编码，可使用 PowerShell 7。

```sh
python -B tools/warm.py compare runtime/registry-warm.json runtime/registry-cold-A.json runtime/registry-cold-B.json
python -B -m unittest discover -s tests/ops -p test_warm.py -v
```

## 结果与隔离

- `OBSERVED` 表示本轮已完成，`MATCH` 仅表示同一查询的页面摘要与冷对照一致。两者退出码为 0。比较保留返回顺序、分页计数和内容，仅排除采样 tick。耗时单独列出，不能据此估算完整冷启动成本。
- `DIFFERENT` 列出不一致的查询。`QUARANTINE` 表示该批已中止，`unresolved` 给出需在私有归档核查的任务号，可能尚未投递或已完成但缺少后续核验。`UNVERIFIED` 表示输入或隔离条件未获确认。这些状态退出码为 2。请保留现场、停止复用并核查，工具不自动重试、取消或重启。
- 每份实例只允许一轮，持久占用标记在 `supervisor/warm.claim`。工具检查监管记录、会话、角色权限、任务集合、摘要、事件与预算。外部生产者无法被此标记强制阻止，必须使用独占副本。异常后不删除标记，不清空队列。
- 回执隐藏实际路径、会话、实例号、模组清单和字段值。环境指纹排除实例号、端口、会话及动态状态，保留主 JAR 摘要、角色策略和运行环境。回执校验和用于发现误改，不能证明来源。仍须留存私有原始归档和停服回执。
- `usage.blocks=0` 与 `usage.chunks=0` 仅表示 MTB 未记入位置或区块预算。工具未核查其他模组的全局队伍、库存、区块票、待处理事件或隐式副作用。这一对照不能授权写入场景复用，也不能替代持久化或故障恢复测试。
