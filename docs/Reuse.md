# GTNH 同服复用和交接检查

`--reuse-check` 让一台新建的 GTNH 2.9.3 专服在一次 JVM 启动内执行四次可逆的方块准备，再用独立任务检查清理后的状态。所有步骤均按原速运行。这项试验只验证同一个固定区域和指定服务端角色的交接。

## 操作

先核对 [发行包与哈希](Build.md) 和 [云端调度](Cloud.md)。操作者已接受 Minecraft EULA、获准启动游戏且持有独占的新实例目录时，可从发行包根目录执行以下 Bash 命令。设置 `S` 为尚不存在的私有实例路径，`PACK` 为已锁定的 GTNH 2.9.3 官方专服 ZIP，`J21` 指向 Java 21，`LOCK` 为现有共享重任务锁。

```bash
set -eu
umask 077
python3 -B tools/instance.py init "$S" --profile gtnh --pack "$PACK" --port 25874 \
    --eula-accepted --allow-writes --jar dist/MineTestBridge-1.0.0.jar
python3 -B tools/cloud.py --lock "$LOCK" --server "$S" --java "$J21" --writes \
    --reuse-check --run-id handoff --reserve-mib 1536 --timeout 1000
python3 -B tools/reuse.py "$S" --audit "$S/supervisor/lab-handoff/reuse.json"
```

- 运行器先核对新世界、空名单、身份与端口、内存、权限和实际 JAR。启动成功后自动提交和等待。默认独占服务器，禁止客户端、其他任务提交者、断线测试、快进和恢复世界。可预先在命令中追加 `--case`，仅在复核通过后顺序执行。后续用例仍应使用互不干扰的区域，不能将这次检查外推到其他写入逻辑。
- 读取 `supervisor/lab-handoff/reuse.json` 和同目录的 `lab.json`。确认 `status=MATCH`、五份完整任务回执、`matched=true`、`clean=true`、`serverExit=0`、`launcherExit=0` 和本次启动身份。复用检查与 JVM 启动时间分列在 `phaseMs.reuse` 和 `phaseMs.startup`。启动只发生一次，不能将省下的四次启动时间当成实测加速倍数。
- 已有已核准的单独限时会话、同样的独占新服和空队列时，也可在 READY 后单独执行 `python3 -B tools/reuse.py "$S"`。请保留输出的单行 JSON 供 `--audit` 使用。此方式与 `--reuse-check` 二选一。独立入口不负责开关服，随原监管器保存退出。独立入口无法重建开服前的世界清单，优先使用上面的云端命令。

## 每次交接的独立预期

| 请求 | 准备动作 | 断言数 |
| --- | --- | ---: |
| 1A | 石头 | 16 |
| 2B | 玻璃 | 16 |
| 3B | 重复玻璃 | 16 |
| 4A | 恢复石头用例 | 16 |
| 5check | 单独复查驻留状态与净空 | 11 |

所有任务都以 `alice / server_actor` 的身份提交，不创建玩家实体。每次先确认角色仍为声明状态，没有背包、联网会话或原版计分板队伍。只读查询 `[8,160,8]` 所在区块并要求初始已加载。工具不申请区块票。若尚未加载，则在写入前拒绝。检查以该格为中心的 3×3×3 区域全部为空、无方块实体，中心格为空气且元数据为零。

前四次用 `world.set` 将固定方块置入空格，等至少 5 刻再读取。移除前核对方块和元数据，`world.break` 仅在目标匹配时执行。再次等待至少 5 刻，核对中心及整个区域净空。每轮确认区块仍在驻留并复查角色。下轮在新任务内重做起始检查。末轮只观察和断言。前四轮每轮计 59 个位置，末轮 28 个位置，各限 1 个区块。

这些方块变化使用原版世界 API，记作 `fixture / native_fixture`。不会触发玩家生存模式的挖掘、掉落和工具消耗流程。手工拆除机器、清除背包、修改存档结果均不属于这个动作集。

## 为什么限定已加载区块

首轮开发构建使用 `[904,160,904]` 新区块。第 3 刻确认原本未加载。第 28 刻 27 格净空通过，第 29 刻中心回读空气。提交卸载后，第 130 刻仍为已加载状态，返回 `BLOCKED / CHUNK_IN_USE`。保留该轮阻断判定。MTB 在 `ForgeContext.unload` 撤销本任务的强加载请求后会检查其他持票者。该次错误出现在 `WorldOps` 等待 100 刻之后，未触发其他持票者的即时拒绝。

官方包中 Hodgepodge 2.7.229 的 `speedupChunkUnload` 和 `throttleChunkGeneration` 均已开启。检查发行字节码发现，`MixinChunkProviderServer_FastUnload` 会略过 `ChunkGenScheduler.shouldProtectFromUnload` 保护的区块。处于新地形阶段的区块及毗邻八格可受保护至 600 刻。该机制与实测现象相符，本次未取得调度器内部状态，无法唯一归因。原版专服 `MinecraftServer.initialWorldChunkLoad` 会加载出生区域，官方包 ArchaicFix 配置 `disableSpawnChunks=false`。因此新模式在固定坐标先核对实际驻留状态。

当前回执明确标记 `chunkMode=resident_no_ticket`。整个计划没有 `world.load`、`world.unload` 或 `load` 参数。未调整原版和模组配置，也不强制卸载。通过结果只能证明任务开始和结束时该区块已加载及该区域净空，不能证明卸载、重载、持久化或票据回收。

## 发生异常时

每次投递和交接都检查实例策略、交换目录、原始请求、监管进程、角色、原版名单、心跳、世界会话和配置摘要。每项任务上限 300 刻、20 秒，接收回执最多等待 25 秒。批次以 75 秒为提交预算，剩余不足 25 秒不再投递。进程中断留下 `supervisor/reuse.claim`，一份实例只允许执行一次。该标记不能阻止其他程序投递，仍要求独占。

一旦受阻或结果不确定，保留 `QUARANTINE` 和已完成的任务前缀。出现 `unresolved` 时按原任务号核查 `mtb/runs/<taskId>/` 下的原始场景、环境、事件、世界差异和最终回执。不要重试、自动拆除、删除标记或清空队列。由监管器保存退出，下一批改用全新实例。离线 `--audit` 重新生成固定请求，核对环境、场景原文、摘要、事件顺序、预算、动作前后值和断言。异常输出 `REVIEW` 并退出 2，不产生游戏写入。

即使结果一致，区块生成及保存、游戏时间推进、光照、其他区块票、延迟事件、模组全局数据、真实角色库存和外部线程均可能产生额外状态。需验证跨重启一致性时另做独立测试。任意机器、订单、玩家和蓝图仍应按其隔离需求使用独立副本。
