# MTB 1.0 API

[协议和队列](../protocol/README.md) · [SDK、CLI、MCP 九工具](SDK.md) · [JSON Schema](../protocol/scenario.schema.json) · [动作表](../protocol/actions.json)

## 一次提交，按编号续查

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

下表共 69 项，所有步骤还需要 `id`、`op`。`pos` 是三整数 XYZ，`key` 是资源键，`nat` 非负，`positive` 正整数，`meta` 范围 0–15。`requires` 可列操作和字段。运行时只可用 `status.capabilities` 与策略允许的子集。`blueprint.*` 须二选一给出 `plan` 或前一步 `source`。观察时 `load=true` 另需写权限。详细语义见 [角色](Actors.md)、[蓝图](Blueprint.md)、[客户端](Client.md)、[Qz](Qz.md)、[GT](GT.md) 和 [GT UI](GT-Client.md)。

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
| `world.reachable` | observe | `at` pos、`end` pos | `maxNodes` positive |
| `observe.tile` | observe | `at` pos | `nbt` bool |
| `observe.machine` | observe | `at` pos、`field` key | — |
| `wait.machine` | observe | `at` pos、`field` key、`expected` any、`ticks` positive | — |
| `observe.performance` | observe | `ticks` positive | — |
| `observe.timeline` | observe | `at` pos、`ticks` positive | — |
| `wait.ticks` | control | `ticks` positive | — |
| `wait.block` | observe | `at` pos、`block` key、`ticks` positive | `meta` meta |
| `assert.equal` | control | `field` str、`expected` any | — |
| `fault.remove` | fault | `at` pos | `block` key、`meta` meta |
| `fault.obstruct` | fault | `at` pos、`block` key | `meta` meta |
| `fault.power` | fault | `at` pos、`enabled` bool | — |
| `fixture.box` | fixture | `at` pos、`item` key、`count` positive | `actor` id、`meta` nat、`byPlayer` bool |
| `fixture.attachBox` | observe | `at` pos | — |
| `fixture.give` | fixture | `item` key、`count` positive | `actor` id、`meta` nat、`slot` nat |
| `fixture.team` | fixture | `team` id | `actor` id |
| `inventory.read` | observe | `targets` strings、`item` key | `meta` nat |
| `inventory.inspect` | observe | `target` str | — |
| `player.transfer` | interact | `from` str、`to` str、`item` key、`count` positive | `meta` nat、`fromSlot` nat、`toSlot` nat |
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
| `gt.timeline` | observe | `at` pos、`ticks` positive | — |
| `gt.discover` | observe | `kind` str | `namespace` str、`name` str、`map` str、`offset` nat、`limit` positive |
| `gt.fixture` | fixture | `at` pos、`machine` str | — |
| `client.pose` | observe | — | — |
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

## 输出和限制

`taskId` 由 `runId.requestId` 组成。`results.<stepId>` 保存步骤结果，`assert.equal.field` 用点分路径引用先前结果。`firstDifference` 给出首个异常、步骤、期望、实际和适用的坐标。`world-diff.json` 中多次扫描按时序保留，修复后应核对最后一次扫描。`world.scan` 按多刻读取并保留未加载标记。`world.clearance` 与 `world.reachable` 用于本平台净空和有限寻路检查，不能代替玩家实走。`observe.tile` 只返回有限的方块实体和 NBT 观察。`fault.power` 是原版红石供电变化。

`events.jsonl` 的序号单调增加，INTENT 在动作前落盘，随后记录 CONFIRMED 或错误。`repro.json` 是首次故障前缀。`REJECTED` 不进入执行，`CANCELLED` 保留已发生效果，`TIMED_OUT` 不等于回滚，`INDETERMINATE` 需要人工对账。证据格式与恢复示例见 [SDK](SDK.md)。

## 扩展边界

- 只增加标量字段时，由独立受信任的测试模组在初始化时调用 `MachineFields.register("namespace:field", version, type, unit, reader)`。类型为 `number / string / boolean`。仅读取传入的有效 TileEntity，返回脱离游戏对象的标量。可直接使用已有场景动作，无需改核心。参见 [SampleMod.java](../adapters/sample/src/main/java/mtb/sample/SampleMod.java)。
- 新操作使用 `Adapters.register(namespace, version, factory, operations...)`，可选客户端 `ClientExtensions.register(namespace, factory, operations...)`。专服为每个任务创建实例，`execute` 返回 null 让出至下一 tick，`close` 释放资源。自定义操作还须在 `tools/contract.py` 选中的协议片段中声明，同步重建主包动作目录和 Python wheel。仅注册 Java 方法不会扩展协议。参见 [GtModule](../adapters/gt/src/main/java/mtb/gt/GtModule.java) 和 [GtClientMod](../adapters/gt-client/src/main/java/mtb/gtclient/GtClientMod.java)。
- ForgeContext 负责加载、坐标、预算和角色检查，可信适配器仍须校验实体、库存、权限及服务端终态。禁止场景指定类名、任意文件、原始包或脚本。通用核心保持 Java 8 和 Gson 边界。
