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

摘要不含原始消息、聊天、完整结果或场景，但保留任务号、步骤名、操作名和坐标。对外分享前仍须检查这些标识。工具不审核截图、物品守恒或断言预期的独立性，不能替代专项验收。

离线自检使用合成归档。

```powershell
python -B -m unittest discover -s tests/ops -p test_diagnose.py -v
```
