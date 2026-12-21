# MTB 1.0 API

0.5.0 支持[多场景调度](Batch.md)、[GT 故障链](GtFaults.md)与[设备手册](BioTechManual.md)。完整刻调度的 GTNH 组合仅按[实验步骤](TimeGT.md)启用。

[协议和队列](../protocol/README.md) · [SDK、CLI、MCP 九工具](SDK.md) · [JSON Schema](../protocol/scenario.schema.json) · [动作表](../protocol/actions.json)

0.4.0 增加 [GT 电池箱与真实加工](GtPower.md) 和 [有界整刻调度](TimeControl.md)。均为可选适配器。常规回归使用不同实例。请求前查询 `capabilities`，结果核对任务的 `mode`。

## 一次提交，按编号续查

新增的 [observe.clock](Clock.md) 将主循环计数、世界总刻与单调时钟对齐。需要新主 JAR，调用前核对能力。新客户端插件还为 [client.gui](Client.md) 提供限定单箱窗口的服务端逐槽对照。

在授权的空白可写测试实例执行。`MTB_ROOT` 指向同机 `mtb/`。如要通过 MCP，先 `mtb_status`，再将 `scene` 交给 `mtb_run` 并指定 `waitSeconds=60`。未完成时用 `mtb_result` 的 `taskId` 和 `nextCursor` 续查。用 `mtb_report` 或 `mtb_image` 取固定证据。MCP 服务不接受文件路径、代码或控制台命令。

```python
from pathlib import Path
from mtb import Bridge, loads

bridge = Bridge()
status = bridge.status()
scene = loads(Path("scenarios/acceptance.json").read_bytes())
scene["worldSession"] = status["worldSession"]
scene["runId"] = "accept-" + status["worldSession"][:50]
ticket = bridge.run(scene, strict_capabilities=True)
print(ticket, flush=True)
result = bridge.wait(ticket["taskId"], timeout=90)
print(result["state"], result["verdict"], result["assertions"], result["firstDifference"])
print(bridge.report(ticket["taskId"], "world-diff.json"))
```

同一会话下原样重复只取得已有任务。客户端超时不代表游戏已取消。遇到不确定状态先查事件、世界和库存。`fixture` 是环境准备，`interact` 使用对应角色原生路径，`observe` 观察，`control` 等待或断言，`fault` 为显式注入。角色和执行侧以每步事件为准。`OBSERVED` 无独立预期。`FINISHED / PASS` 需要正数断言，遇到预期故障也要核对是否出现对应错误与坐标。

## 动作索引

下表共 89 项，所有步骤还需要 `id`、`op`。`pos` 是三整数 XYZ，`key` 是资源键，`nat` 非负，`positive` 正整数，`meta` 范围 0–15。`requires` 可列操作和字段。运行时只可用 `status.capabilities` 与策略允许的子集。`blueprint.*` 须二选一给出 `plan` 或前一步 `source`。观察时 `load=true` 另需写权限。详细语义见 [角色](Actors.md)、[蓝图](Blueprint.md)、[客户端](Client.md)、[Qz](Qz.md)、[GT](GT.md) 和 [GT UI](GT-Client.md)。

| 操作 | 模式 | 必填参数与类型 | 选填参数与类型 |
| --- | --- | --- | --- |
| `discover` | observe | `kind` str | `namespace` str、`offset` nat、`limit` positive |
| `world.load` | fixture | `at` pos | — |
| `world.unload` | fixture | `at` pos | — |
| `world.chunk` | observe | `at` pos | — |
| `world.get` | observe | `at` pos | — |
| `world.set` | fixture | `at` pos、`block` key | `meta` meta、`load` bool |
| `world.break` | fixture | `at` pos | `block` key、`meta` meta |
| `world.scan` | observe | `at` pos、`size` pos | `load` bool |
| `world.clearance` | observe | `at` pos、`size` pos | — |
| `world.reachable` | observe | `at` pos、`end` pos | `maxNodes` positive、`maxStep` nat、`maxDrop` nat |
| `observe.tile` | observe | `at` pos | `nbt` bool |
| `observe.machine` | observe | `at` pos、`field` key | — |
| `observe.series` | observe | `at` pos、`fields` strings、`ticks` positive | — |
| `wait.machine` | observe | `at` pos、`field` key、`expected` any、`ticks` positive | `compare` str、`stable` positive |
| `observe.performance` | observe | `ticks` positive | — |
| `observe.clock` | observe | `ticks` positive | `stopAtGapMs` positive |
| `observe.timeline` | observe | `at` pos、`ticks` positive | — |
| `wait.ticks` | control | `ticks` positive | — |
| `wait.block` | observe | `at` pos、`block` key、`ticks` positive | `meta` meta、`stable` positive |
| `assert.equal` | control | `field` str、`expected` any | — |
| `assert.range` | control | `field` str、`min` number、`max` number | — |
| `assert.delta` | control | `before` str、`after` str、`expected` number | — |
| `assert.total` | control | `fields` strings、`expected` number | — |
| `fault.remove` | fault | `at` pos | `block` key、`meta` meta |
| `fault.obstruct` | fault | `at` pos、`block` key | `meta` meta |
| `fault.power` | fault | `at` pos、`enabled` bool | — |
| `time.window` | control | `ticks` positive、`rate` positive | `holdMs` nat、`at` pos、`untilBlock` key |
| `fixture.box` | fixture | `at` pos、`item` key、`count` positive | `actor` id、`meta` nat、`byPlayer` bool |
| `fixture.attachBox` | observe | `at` pos | — |
| `fixture.give` | fixture | `item` key、`count` positive | `actor` id、`meta` nat、`slot` nat |
| `fixture.team` | fixture | `team` id | `actor` id |
| `inventory.read` | observe | `targets` strings、`item` key | `meta` nat |
| `inventory.inspect` | observe | `target` str | — |
| `player.transfer` | interact | `from` str、`to` str、`item` key、`count` positive | `meta` nat、`fromSlot` nat、`toSlot` nat |
| `player.swap` | interact | `box` str、`slot` nat、`hotbar` nat | `actor` id |
| `player.race` | interact | `from` str、`contenders` strings、`item` key | `meta` nat |
| `player.teleport` | fixture | `at` pos | `actor` id |
| `player.move` | interact | `at` pos | `actor` id |
| `player.look` | interact | `yaw` int、`pitch` int | `actor` id |
| `player.sneak` | interact | `enabled` bool | `actor` id |
| `player.select` | interact | `slot` nat | `actor` id |
| `player.interact` | interact | `at` pos | `actor` id、`face` nat |
| `fault.denyInteraction` | fault | `at` pos | `actor` id |
| `player.break` | interact | `at` pos | `actor` id、`face` nat |
| `player.disconnect` | interact | — | `actor` id |
| `player.reconnect` | interact | — | `actor` id |
| `player.state` | observe | — | `actor` id |
| `blueprint.capture` | observe | `at` pos | `plan` object、`source` id、`anchor` array、`rotation` int、`mirror` str、`load` bool |
| `blueprint.build` | fixture | `at` pos | `plan` object、`source` id、`anchor` array、`rotation` int、`mirror` str、`load` bool、`supply` array |
| `blueprint.verify` | observe | `at` pos | `plan` object、`source` id、`anchor` array、`rotation` int、`mirror` str、`load` bool、`baseline` id、`clearance` bool、`unchanged` bool、`offset` nat |
| `gt.read` | observe | `at` pos | `side` str、`offset` nat、`limit` positive |
| `gt.ports` | observe | `at` pos | — |
| `gt.timeline` | observe | `at` pos、`ticks` positive | — |
| `gt.discover` | observe | `kind` str | `namespace` str、`name` str、`map` str、`offset` nat、`limit` positive |
| `gt.powerSetup` | fixture | `at` pos | `emptyBuffer` bool、`fullStack` bool、`shortBatch` bool |
| `gt.powerCut` | fault | `at` pos | — |
| `gt.powerRestore` | fault | `at` pos | — |
| `gt.powerConnect` | fixture | `at` pos | — |
| `gt.powerFeed` | fixture | `at` pos | — |
| `gt.waitFull` | observe | `at` pos、`ticks` positive | — |
| `gt.powerRead` | observe | `at` pos | — |
| `gt.fixture` | fixture | `at` pos、`machine` str | — |
| `client.pose` | observe | — | — |
| `fault.disconnect` | fault | — | — |
| `client.gui` | observe | — | `offset` nat、`limit` positive |
| `client.frames` | observe | `frames` positive | — |
| `client.parallel` | observe | `peer` id、`frames` positive | — |
| `client.parallelChest` | interact | `peer` id、`at` pos | `race` bool |
| `client.view` | fixture | `at` pos、`yaw` int、`pitch` int | — |
| `client.capture` | observe | — | `gui` bool、`thirdPerson` nat、`fov` int |
| `client.emptyHand` | interact | — | — |
| `client.open` | interact | `at` pos | — |
| `client.transfer` | interact | `at` pos、`slot` nat、`item` key、`count` positive | `meta` nat |
| `client.close` | interact | `at` pos | — |
| `qz.read` | observe | `card` id、`sha256` str | — |
| `qz.project` | interact | `at` pos | `anchor` array、`rotation` int、`mirror` str |
| `qz.reopen` | observe | `at` pos、`instance` str | `anchor` array、`rotation` int、`mirror` str |
| `qz.provision` | fixture | — | `deficit` nat、`batchItems` positive |
| `qz.prepare` | interact | — | `bySlot` bool |
| `qz.construct` | interact | — | — |
| `qz.inspect` | observe | — | — |
| `qz.remove` | interact | — | — |
| `gtclient.open` | interact | `at` pos、`reading` id | — |
| `gtclient.inspect` | observe | `at` pos | `capture` id |
| `gtclient.close` | interact | `at` pos | — |
| `biotech.open` | interact | — | — |
| `biotech.inspect` | observe | — | `capture` id |
| `biotech.turn` | interact | `button` id | — |
| `biotech.close` | interact | — | — |

## 单人连接故障

`fault.disconnect` 是专门的联网故障场景。默认不注册，单人私有启动器显式启用后仅限一个 `real_client`，不能传入额外角色、目标或消息。其后只能写断言。专服端核对回环、白名单、身份与客户端空闲授权，单次断开后还要读到原连接已关且名单清空。重连由启动器在新进程执行，不在任务内自动重放。见 [复测顺序](tests/下一版-增量复测.md)。

## 数值断言和逐刻观察

[箱子守恒](../scenarios/world/conservation.json) 演示从七件物品中转入三件。前后库存均从游戏读取。引用形如 `after.counts.1`，仅指向本任务已经确认的步骤和下标，不能执行表达式。

- `assert.range` 要求 `min ≤ field ≤ max`。上下界相等时也允许。支持有符号整数和小数。
- `assert.delta` 计算 `after − before`，例如支出三件填 `expected=-3`。两个路径须不同。
- `assert.total` 加总 2 至 32 个不同路径，与独立给定的 `expected` 对照。不要把同一库存的两个别名或不同单位相加。
- 服务端按 JSON 数值做十进制比较，避免大整数转双精度后丢失差异。缺字段和类型错误分别返回 `FIELD_UNAVAILABLE` 和 `FIELD_TYPE`。布尔值、数字字符串和 null 不能充当数值。有效观测不符合预期时给出 `ASSERTION_FAILED`，差值和总量还会列出各项操作数。Python 原生浮点数的写入精度取决于输入，精确业务计量优先用整数单位。

[空炉采样](../scenarios/sample/series.json) 使用外部只读 SPI。无插件时相关字段缺失，应在场景开始前拒绝。位置预算同时计入蓝图体积和采样字段读数。不要将观察值自动填回预期。

- `observe.series` 在同一个方块实体上每刻读取 1–8 个不同字段，长度为 1–200 刻，总计最多 1,024 个值，行数据上限 256 KiB。每次字段读取消耗一个位置预算。`fields`、`columns`、`samples[i].values` 和 `changes` 的列顺序一致。后者统计相邻采样中值改变的次数。被替换的实体、不可读值或断档都不会被补值。只有同一刻各字段由同一游戏线程顺序读取的保证。
- `wait.machine` 接受 `compare=eq|ne|lt|lte|gt|gte`，默认精确相等。两种相等判断要求类型一致，排序比较仅接受数值。`wait.machine` 和 `wait.block` 可传 `stable`，表示连续满足条件所需的服务端刻数，默认 1。初次观察算第 0 刻，包含截止刻。缺刻或不满足会重置连续计数。
- `window` 保存实际观测区间、连续和最长命中数。运行时可查看 `progress.json`。先执行上述空炉场景后，再提交 [超时负例](../scenarios/sample/series-timeout.json)，预期第 4 刻仍未点燃，5 次读数均为 false，返回 `BLOCKED / CONDITION_TIMEOUT`。超时本身不会产生通过断言。

## 输出和限制

`taskId` 由 `runId.requestId` 组成。`results.<stepId>` 保存步骤结果，`assert.equal.field` 用点分路径引用先前结果。`firstDifference` 给出首个异常、步骤、期望、实际和适用的坐标。`world-diff.json` 中多次扫描按时序保留，修复后应核对最后一次扫描。`world.scan` 按多刻读取并保留未加载标记。`world.clearance` 与 `world.reachable` 用于本平台净空和有限寻路检查，不能代替玩家实走。`observe.tile` 只返回有限的方块实体和 NBT 观察。`fault.power` 是原版红石供电变化。

`events.jsonl` 的序号单调增加，INTENT 在动作前落盘，随后记录 CONFIRMED 或错误。`repro.json` 是首次故障前缀。`REJECTED` 不进入执行，`CANCELLED` 保留已发生效果，`TIMED_OUT` 不等于回滚，`INDETERMINATE` 需要人工对账。证据格式与恢复示例见 [SDK](SDK.md)。

## 扩展边界

- 只增加标量字段时，由独立受信任的测试模组在初始化时调用 `MachineFields.register("namespace:field", version, type, unit, reader)`。类型为 `number / string / boolean`。仅读取传入的有效 TileEntity，返回脱离游戏对象的标量。可直接使用已有场景动作，无需改核心。参见 [SampleMod.java](../adapters/sample/src/main/java/mtb/sample/SampleMod.java)。
- 新操作使用 `Adapters.register(namespace, version, factory, operations...)`，可选客户端 `ClientExtensions.register(namespace, factory, operations...)`。专服为每个任务创建实例，`execute` 返回 null 让出至下一 tick，`close` 释放资源。自定义操作还须在 `tools/contract.py` 选中的协议片段中声明，同步重建主包动作目录和 Python wheel。仅注册 Java 方法不会扩展协议。参见 [GtModule](../adapters/gt/src/main/java/mtb/gt/GtModule.java) 和 [GtClientMod](../adapters/gt-client/src/main/java/mtb/gtclient/GtClientMod.java)。
- ForgeContext 负责加载、坐标、预算和角色检查，可信适配器仍须校验实体、库存、权限及服务端终态。禁止场景指定类名、任意文件、原始包或脚本。通用核心保持 Java 8 和 Gson 边界。
