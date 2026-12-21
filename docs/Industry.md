# Forge 1.7.10 玻璃生产线

在空白隔离实例运行 [glass-line.json](../scenarios/industry/glass-line.json)。这一条场景包含两次断流、恢复、配方周期与交付断言。使用专服主 JAR 和原版方块，不需要客户端、Qz 或字段示例插件。本地 Forge 开发构建的产线和重启复核已通过，云端候选另验。

## 运行条件

仅用操作者已接受 EULA 的独立 Forge 实例。初始化时显式启用 `--industry-fixtures`，只为这个副本的默认写名单增加 `minecraft:hopper`。需具备普通写权限和 `alice/server_actor`。不要对原有实例手工放宽策略。预留空间为 [999,78,999] 至 [1003,83,1002]。首轮检查此范围全部为空。第二轮保留原实例、换启动会话和运行号。

下例沿用[云端任务单](tests/Gemini-复测任务.md)已核验的发布包、私有目录、内存预检和共享锁函数。仅限包含本场景和新初始化开关的候选。第一条任务完成后先核实报告和干净停服，再执行第二段。

```bash
initialize_server "$W/glass" forge 25839 --industry-fixtures
run_lab "$W/glass" "$J8" glass1 --case scenarios/industry/glass-line.json
```

```bash
run_lab "$W/glass" "$J8" glass2 --case scenarios/industry/glass-reload.json
python3 -B tools/audit_lab.py --work "$W" --release RELEASE.json --expect glass1 glass2 --out "$R/glass-audit"
```

使用 SDK 或 MCP 时同样要先检查实例策略和场地，绑定当前会话再提交。每段只提交一次。出现未决动作时检查事件、箱子、漏斗与炉膛，禁止重发整条生产线。

## 独立预期

| 阶段 | 预期和证据 |
| --- | --- |
| 装配 | 出料箱在 [1000,78,1000]，向上依次为出料漏斗、熔炉、进料漏斗和砂箱。熔炉东侧为朝西的燃料漏斗，上方为煤箱。三个漏斗原始元数据分别为 0、0、4。 |
| 断料 | 给侧漏斗和出料漏斗邻格施加红石，元数据变为 12 和 8。服务端角色通过原生箱子转移送入两份砂和一份煤。等待 40 刻后煤仍在箱内，炉内恰有两份砂且尚未燃烧。 |
| 恢复供料 | 移除侧面红石，40 刻内出现点燃熔炉。原版一份煤有 1,600 燃烧刻，每份砂需 200 刻。点火当刻赋值 1,600 并完成第一刻加工，首周期内 `BurnTime + CookTime = 1601`。 |
| 出料堵塞 | 等待 240 刻后炉内应有一份砂和一份玻璃，计数和为 2，计时和为 1,401。再等 180 刻，炉内应仅有两份玻璃，出料箱为空。计时允许相邻动作间存在提交开销。 |
| 恢复出料 | 解除出料红石并等待 40 刻，出料箱第 0 格恰有两份未标记玻璃。角色、两只供料箱、炉膛和三个漏斗均无残余。检查 `FINISHED / PASS`、88 步和 39 个断言。 |
| 重启重读 | [glass-reload.json](../scenarios/industry/glass-reload.json) 只加载区块、等待和读取。核对七个设备、方向、空槽与交付栈。检查 27 步和 18 个断言。比对两次 `worldSession` 不同、实例相同、均正常停服，单独通过重读无法证明曾重启。 |

时间预期来自本地 Forge 1.7.10 开发依赖中 `TileEntityFurnace.getItemBurnTime` 和 `updateEntity` 的煤燃料常量、更新次序和配方周期。以游戏刻计算，墙钟仅用于超时。炉内 NBT 的 `BurnTime` 和 `CookTime` 分别代表剩余燃烧刻和本周期已加工刻。无输入时余火继续消耗，重启检查不要求特定剩余燃料值。

## 验证边界

夹具负责准备三个空箱、临时支撑、角色定位与供料。服务端角色潜行放置熔炉和漏斗，真实容器路径完成两次入箱，全部加工、物流及故障后的恢复由原版游戏更新。红石控制漏斗，不能作为机器断电证据。此用例未加速，未直接写入玻璃或炉内结果，不涵盖登录玩家、客户端同步或 GT 能量网络。GT 适配器目前支持空载设备和端口观察，实际供电与生产仍需独立适配。

离线使用 `python -B -m unittest discover -s tests/python -p test_industry.py -v` 核对契约、权限、朝向、故障窗口和固定预期。离线通过不计生产实测。
