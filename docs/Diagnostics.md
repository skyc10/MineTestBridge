# 单任务离线故障摘要

在仓库根目录读取已归档的单次尝试。输入应保留 `runs/<taskId>` 层级，不能只给批次汇总。以下路径为示例。

```powershell
python -B tools/diagnose.py runtime/private/mtb/runs/world.timeout
python -B tools/diagnose.py runtime/private/mtb/runs/world.timeout --out build/local-diagnosis
```

标准输出为 JSON。`--out` 额外写入 `diagnosis.json` 和 `diagnosis.md`。输出目录的父目录要已存在，目标须为交换目录外的新目录。命令不连接游戏、不投递任务、不修改归档。

## 读报告

- 先看原始 `state` 与 `verdict`。`diagnostic=CONSISTENT` 和退出码 0 仅表示所检查的归档记录一致。原来的 FAIL、BLOCKED 或 OBSERVED 均保留。
- 工具核对 `scenario.json` 摘要及任务身份、`events.jsonl` 顺序、时钟、动作与 `summary.json` 的回执。检测到记录矛盾、必要文件缺失或格式不兼容时返回 `UNVERIFIED`，退出码 2。中断恢复可能没有终态事件，此时保留仍可对照的事件并标记 `terminalEvent=false`。输出目录错误也会退出 2。
- `timeline` 按序号保留末尾 12 条事件。`lastConfirmed` 覆盖整个日志。`pending` 记录有意图但未见确认或错误的操作。即使投料已完成，停服时未决的施工仍需核查世界与材料状态，禁止直接重发。
- `firstDifference` 只提取回执已有的错误码、步骤、坐标及受支持的局部证据。缺字段表示没有提取到，不能推断为零。等待超时可看连续命中和漏采次数，客户端差异可看计数，双端渲染可看带符号的重叠毫秒数。`suggestion` 仅提供排查方向。
- 若归档包含 `repro.json`，通过 SDK 校验其与原场景失败前缀一致后给出 `includedSteps`。空值表示没有已核对的前缀。前缀未证明最短，命令从不自动回放。另行复现前要核对依赖、版本和世界初态，在全新或恢复后的隔离世界使用新会话和新任务号。

## 双端证据

`paired` 按场景顺序列出已有回执的 `client.parallelChest` 和 `client.parallel`。每行的 `confirmed` 对应本步确认事件。任务仍可能因后续步骤失败。工具复用仓库 `tests/client` 中的阶段、时间线和帧窗口校验，需保留这些模块。

| coverage | 可以核对的内容 |
|---|---|
| STAGES | 同一窗口内的箱子检查、点击和同步阶段，按原场景取舍 |
| TICK_TRACE | 额外核对逐 tick 采样和上次共同一致的阶段，列出服务端采样数、遗漏数和不可用数 |
| EMPTY_BEFORE_CLICK | 逐 tick 记录显示箱子为空，检查阶段已中止 |
| LEGACY_FRAMES | 两端原始帧窗口及相对起止毫秒 |
| FRAME_BARRIER | 额外核对预热、统一放行、采样及服务器回执 |
| NO_PAIRED_RECEIPTS | 未提取到本工具支持的成对回执，无法据此归因 |

服务端库存三元组按 viewer、viewer2、箱子排列。客户端二元组按该玩家、箱子排列。`recipient` 仅根据服务端前后增减确定。`mismatches` 列出同步阶段读数仍不一致的端。点击阶段分别保存可取判断 `slotCanTake`、本地返回栈标志 `clickReturnedStack`、点击前、即时和预测库存。旧版缺项为 null。即使本地返回标志为 false，也可能观察到服务端已完成转移。阶段回执无法确定包顺序或具体模组责任。

服务端派发和收到回执使用服务端 tick，客户端的 `clientTick` 和 `clickTick` 使用各自本地时钟，不跨端相减。帧窗口只适用于同机回环，`signedOverlapMs` 为最早结束减最晚开始，非正值表示没有正时长的共同采样。渲染重叠无法证明同时点击。

摘要不含原始消息、聊天、完整结果或场景，但保留任务号、步骤名、操作名和坐标。对外分享前仍须检查这些标识。工具不审核截图、任意物品守恒或断言预期的独立性，不能替代专项验收。

离线自检使用合成归档。

```powershell
python -B -m unittest discover -s tests/ops -p test_diagnose.py -v
```
