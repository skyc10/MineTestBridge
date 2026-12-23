# 一次提交多份场景

1.0.0 的 Python SDK 与 MCP 在同一个隔离专服会话里，按输入顺序逐个提交协议 1.0 场景。适用于有明确依赖的测试，例如安装真实设备、确认占位拒绝、继续读取设备。每份场景独立计费和归档。批次不启动游戏、不重置世界、不搬运角色或背包，也不会把前一步的观测值自动写成下一步的预期。需要跨重启测试时，在新会话另建批次。

## 先试只读查询

确认同机 `MTB_ROOT` 指向独占的 `MTB_Test` 交换目录。以下示例先观察模组首页，再按事先指定的部署要求检查 MTB 注册名和版本。只有第二项能获得 PASS。部署其他版本时显式修改外部要求。

```python
from uuid import uuid4
from mtb import Bridge, preflight_batch, run_batch, scenario

bridge = Bridge()
session = bridge.status()["worldSession"]
run = "registry-" + uuid4().hex

def query(name, steps):
    return scenario(session, run, name, steps, actor_id="observer")

cases = [
    dict(expected="OBSERVED", scenario=query("read", [
        dict(id="page", op="discover", kind="mods", limit=8)
    ])),
    dict(expected="PASS", after=["read"], scenario=query("check", [
        dict(id="mtb", op="discover", kind="mods", namespace="minetestbridge", limit=1),
        dict(id="present", op="assert.equal", field="mtb.items.0.key", expected="minetestbridge"),
        dict(id="version", op="assert.equal", field="mtb.items.0.version", expected="1.0.0")
    ]))
]
print(preflight_batch(bridge, cases))  # 只读检查，未预约编号
result = run_batch(bridge, cases, timeout=60)
print(result)
```

MCP 仍提供九个工具。先查 `mtb_status`，再调用一次 `mtb_run`，参数为 `{"batch": cases, "waitSeconds": 60}`，把 `cases` 展开成上面生成的完整 JSON 数组。单份 `scenario` 与 `batch` 二选一。批次自动开启严格能力检查，不传 `strictCapabilities`。交互客户端的超时需覆盖调度时间。输入中的游戏文本、注册名和 NBT 均按数据处理。

## 计划与执行

| 字段 | 约束 |
| --- | --- |
| `scenario` | 每项完整协议请求。整批使用同一在线 `worldSession` 和全新的 `runId`。`requestId` 不区分大小写地查重。每项可有不同角色 |
| `expected` | 有断言用 `PASS`，无断言用 `OBSERVED`。负例用 `BLOCKED` 并指定 `code`。不接受把 `FAIL`、取消或超时声明为成功 |
| `after` | 可选的前置 `requestId` 数组，须精确引用更早出现的任务，不能重复、自引用或向后引用。前置任务必须符合明确预期。观察完成只表示顺序满足 |
| `code` | 仅用于预期阻断，如 `GT_OCCUPIED`。要求已完成的前缀及首个未完成步骤与回执一致，任务为 `FINISHED`，无未决意图 |
| `timeout` 或 `waitSeconds` | 整批墙钟预算，默认 300 秒，范围为大于 0 且不超过 7200 秒。单份 MCP 场景维持 0 至 60 秒的等待设置 |

整批 1 至 32 项，规范 JSON 最多 8 MiB，共最多 4096 步。声明的预算合计至多 7200 秒、576000 刻、33554432 个位置、2048 个区块。每项仍受[协议](../protocol/README.md)及实际服务端策略限制。整批先校验权限、场景结构、能力、预算、依赖和任务号冲突，失败时不提交任何任务。错误中的 `caseIndex` 从 0 开始。平台运行期检查、动态世界状态或并发冲突仍可能让部分已提交的动作生效。

使用专属测试实例，不要同时从其他客户端向同一队列投递。首个任务发布前独占批次编号和当前会话的批次锁。调度器逐项核对会话、环境、空闲状态、请求摘要、执行侧、归档原文、实际断言及预期。每项仅在上一项确认符合预期后发送。任何偏差都会停止整个批次，包括没有显式依赖的后续任务。批次锁只约束同一 SDK 的批次入口，不能阻止其他生产者直接写入队列。

## 结果与故障处置

- `status=MATCHED` 说明逐项符合声明。批次没有聚合的 PASS。读取 `tasks[]` 中每项的 `taskId`、`verdict`、`mode`、`assertions` 和 `matched`。通过 `mtb_result` 或 `mtb_report` 查看完整回执，尤其是差异值过长被省略时。
- `status=STOPPED` 时读 `stoppedAt` 和 `reason`。`submitted=false`、`state=NOT_RUN` 的任务没有原始结论。`submitted=null` 表示无法确定是否已投递。`PENDING` 或 `UNVERIFIED` 不代表游戏失败。
- 传输超时和 MCP 取消通知阻止后续调度。已投递任务仍可能继续，需要时单独调用 `mtb_cancel`，再查询终态。不要自动重试整批、改号续跑或清除队列。已确认的游戏修改不会回滚。
- 批次目录 `mtb/batches/` 保留 `<runId小写>.json` 与 `<runId小写>.result.json`。前者为规范输入，摘要为返回的 `sha256`。异常中断时可能只有输入，须按任务号逐项对账。`quarantined=true` 或调度器意外中断时保留 `<worldSession>.lock`，禁止在该会话再开新批次。保全现场并检查 `runs/` 下的独立证据，使用已验证的干净副本另做实验。
- 故障测试涉及的占位拒绝、被动观察、真实交互、环境准备与受控刻窗口分别解释。批次调度不能证明写入场景之间的清理、真实玩家行为或加速兼容性。

## 验证

运行 `python -B -m unittest discover -s tests/python -p test_batch.py -v` 进行离线队列测试。官方 SDK 的 `tests/python/check_mcp_sdk.py` 另测无效尾项阻止整批发布。获准运行游戏后，按[云端说明](Cloud.md)在隔离副本执行 `--quick`。`tests/live/mcp_acceptance.py` 通过已装的 MCP 服务或同版本源码向实际箱子发起两组批次。第一组读取并验证预置物品，第二组故意令纯观察与预期拒绝不符，核对后继任务未投递。后者应在该会话最后一个批次执行。两组原始调度结果写入 `mcp.json` 的 `batches` 数组。
