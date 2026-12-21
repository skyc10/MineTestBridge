# 双客户端单箱槽 0 的变化记录

在 [双人同箱测试](Client.md) 中，两个客户端分别监听自己当前打开的原版单箱。时间线可记录一次客户端刻内先清空又恢复的槽 0。原有的专服库存守恒、双端计数与同步超时判定保持不变。

成功报告从 `results.dual.timeline` 开始查找，失败时从 `firstDifference.timeline` 查找。沿 `actors.<角色>.exchanges.<阶段>.client.slotTrace` 读取。以下为合成示例。

```json
{
  "windowId": 6,
  "initial": 1,
  "callbacks": 5,
  "omittedChanges": 0,
  "changes": [
    {"tick": 10, "slot0": 0, "localClick": true},
    {"tick": 10, "slot0": 1, "localClick": true},
    {"tick": 11, "slot0": 0, "localClick": false}
  ]
}
```

| 字段 | 读法 |
| --- | --- |
| `windowId` | 当前角色在开窗回执确认的窗口号。关窗阶段仍引用这个窗口。 |
| `initial` | open 阶段取监听开始时的槽值，其余阶段沿用上一段最后观察到的值。0 表示空，正数表示无 NBT、元数据 0 的原版石头数，−1 表示其他物品。 |
| `callbacks` | 该箱子的 `InventoryBasic.markDirty` 触发的监听次数。一次写槽可能触发多次通知，其他槽变化也可能触发通知。每次仅查看槽 0。 |
| `changes` | 按回调顺序保留槽值变化，重复值不记。每段最多 16 条，超限保留首尾各 8 条，`omittedChanges` 表示删去的中间变化条数。 |
| `tick` | 该客户端下一次 MTB END 采样的刻号。两个客户端和专服各自计时，不能直接比较刻号大小。 |
| `localClick` | 仅在本客户端执行 MTB 发起的原版 `windowClick` 调用期间为 true。false 包括该调用以外的一切来源。 |

监听从客户端确认打开匹配的 27 槽 `GuiChest` 和 `InventoryBasic` 开始，在主动关窗前解除。首次确认前的变化不可见。指令之间的记录并入下一份回执。取消、窗口或连接变化、处理失败、等待过期时停止监听。遇到不支持的容器实现、非客户端线程回调或读取异常，返回 `{"unavailable":true}`。不在同一窗口中重新注册。旧报告可完全没有此字段。

这是客户端本地观察。整窗写入可能暴露临时状态，未触发通知的变化也可能遗漏。记录无法证明交易包的发送、到达、服务端处理顺序、确认结果或具体模组归因。请结合 `beforeClick`、`afterClick`、`observations`、服务端的权威库存与 `lastAgreement` 判断。监听使用 `IInvBasic`，不会添加容器同步接收者、主动同步、重发交易或写入槽位。

执行 `python -B tests/client/check.py` 可检查审计规则。如果本地具备 Forge 开发 SDK 与 Gson，测试还会调用 SDK 的 `InventoryBasic` 监听列表，传入合成槽数，验证同刻变化和清理。实机复测使用 [双端场景和审计命令](Client.md)，在每位角色的 open、inspect、click、sync 和 close 回执中核对新增字段，缺失的旧证据无法补录。

## 专服观察窗口

`actors.<角色>.worldEnd` 以本次任务的专服刻作为索引。监听开始时首个世界 END 已经过去，因此比同一角色的 `server` 少一个样本。两处分别保留至多 32 段。Forge 的容器检查次数从上次专服 END 后开始累计，在世界 END 只读，在专服 END 读取后归零，两个计数不能相加。

- `openingCounter`、`lastCounter` 是原版专服计数器的无符号 32 位值，前者对应开始监听的专服 END。只有同一线程、同一世界、同计数器的一次回调才能配对。
- `gaps` 单列没收到回调、重复、计数器不符、读值不可用四种情况。缺失采样时 `unavailable=true`，该段世界时钟用 −1 表示未配对。不会用相邻刻数据填充。
- 离线报告的 `paired.timeline.actors.<角色>.slot0Transition` 只在争抢时提供。它列出从下发点击到确认同步之间，首次在相邻观测点看到同窗槽 0 从 1 变 0 的区间，以及区间两端的缓存和权限。未观察到该区间时为 null。
- Forge 1.7.10 的常规主循环在世界 END 之后、专服 END 之前执行网络更新。模组也可能在这段时间内操作容器。观测不能证明某个包在哪一刻处理、客户端收到了哪个包或哪一模组导致不同步。保留原始 `CLIENT_DESYNC` 及双方读数，不对失败实例强制刷新。

历史报告没有 `worldEnd` 或 `slotTrace` 时，常规审计只核对实际存在的字段。复核本修订版可按 [专服和客户端联审](Client.md) 显式要求新增证据。
