# MineTestBridge · MTB 1.0.0

[下载 1.0.0 正式版](https://github.com/skyc10/MineTestBridge/releases/tag/v1.0.0) · [安装指南](docs/DELIVERY-M4.md) · [验证范围](docs/tests/1.0.0-修订复测.md)

面向隔离专服的首个正式版，沿用协议 1.0 和 89 个动作。请使用同一发行包中的模组、SDK 和 MCP。GTNH 倍速仍属实验功能，手册显示和多人同步的限制见下方记录。

## 1.0.0 批次回归

- [SDK 与 MCP 多场景提交](docs/Batch.md)可一次预检并顺序执行 1 至 32 项。[同服复用](docs/Reuse.md)只覆盖专用区域可逆操作。
- [GT 断供、恢复和漏斗物流](docs/GtFaults.md)使用原速。[GTNH 整刻实验](docs/TimeGT.md)使用独立原装专服。
- [BioTech 0.2.0-preview.1 手册测试](docs/BioTechManual.md)使用独立真实客户端。见[0.5.0 历史实测](docs/tests/0.5.0-实机记录.md)、[复测步骤](docs/tests/1.0.0-修订复测.md)。



在隔离的 Minecraft 专服中提交一个完整 JSON 场景，自动执行原生交互、等待条件、检查世界与库存并保存报告。Python SDK、CLI 和 MCP 共享协议 1.0。首发支持 Minecraft 1.7.10、Forge 10.13.4.1614 和 GTNH 2.9.3。

**1.0.0 仅用于隔离测试环境。按同一提交和实际 JAR 查验收记录。** 第一版 `0.1.0 / e583e6e999ff` 已通过 P0，P1 部分通过，P2 暂停。`0.2.0 / 49123e5d75aa` 已留档，未启动实测。各个包使用独立目录、实例和证据。

| 要做的事 | 从这里开始 |
| --- | --- |
| 测 1.0.0 | [修订短测](docs/tests/1.0.0-修订复测.md) · [增量核查与四项增补](docs/tests/下一版-增量复测.md) · [本版全量复测单](docs/tests/Gemini-复测任务.md) |
| BioTech 0.3.0 试用参考 | [BioTech 联调单](docs/BioTech联调.md) · [交付和已知限制](docs/DELIVERY-M4.md) |
| 启动隔离实例 | [云端配置](docs/Cloud.md) · [安装与卸载](docs/DELIVERY-M4.md) |
| 调用 SDK、CLI 或 Codex MCP | [接入方法](docs/SDK.md) · [API](docs/API.md) · [协议](protocol/README.md) · [一份完整场景](scenarios/acceptance.json) |
| 构建与核对 | [构建、工具链与第三方许可](docs/Build.md) · [协作规范](AGENTS.md) |
| 了解已测范围 | [本版验证边界](docs/tests/1.0.0-修订复测.md) · [0.2.0 离线检查](docs/tests/next-2026-12-21.md) · [历史实测](docs/tests/ct112-2026-12-21.md) · [开发记录](DEVLOG.md) · [路线](docs/ROADMAP.md) |

## 0.4.0 工业回归（上一版）

- [GT 电池箱与 LV 电炉](docs/GtPower.md) 支持按原速供电、空箱恢复、满仓和重启复核，保留加工轨迹与两端能量账。
- [有界时间控制](docs/TimeControl.md) 是单独的 `mtb_time` 适配器。仅限无客户端的精简 Forge，需要操作员显式启用。GTNH 继续按原速运行。
- [冷源复用](docs/Cold.md) 从已核对的空白 Forge 世界复制独立实例。[只读批次](docs/Warm.md) 比较多次注册表查询与两个独立实例。
- [专项测试与复现](docs/tests/0.4.0-修订复测.md) 和 [开发构建记录](docs/tests/0.4.0-实机记录.md) 单独列出已测范围。

## 之前的增量

[本地 Forge 第二批实测](docs/tests/2026-12-21-并行第二批.md)覆盖 MCP 短测、真实产线与重启复核。测试使用开发构建和源码 MCP，云端单客户端与 GTNH 另行验证。

开发树已加入[冻结验证](docs/Freeze.md)、[原速逐刻计时](docs/Clock.md)、[熔炉物流与断流恢复](docs/Industry.md)、[单箱两端对照](docs/Client.md)、[双端故障分析](docs/Diagnostics.md)、[蓝图差异图](docs/Spatial.md)和[只读探索计划](docs/DiscoveryPlan.md)。当前动作表为 89 项。包含 `observe.clock` 的场景需要本分支的主 JAR 和 SDK。

- 0.2.1 限制 Qz 发料来源槽为 0–35，增加双端统一采样、库存监听和服务端刻末对照。新增 [分组计划](scenarios/qz/groups.py)、可选的原生建造吞吐模式、[阶段用时分析](tools/timings.py)和并行离线检查。实机效果待测。

- [原版交换](scenarios/actors/swap.json)与[物品守恒](scenarios/world/conservation.json)支持指定箱槽和快捷栏，核对每次原生点击、关窗后的实际库存及增减量。
- [逐刻序列](scenarios/sample/series.json)可把多个机器字段放在同一时间轴。先用 [MCP 只读探索](docs/SDK.md)选择下一步，另给独立预期才生成回归断言。
- [立体通行检查](docs/Blueprint.md)、[GT 六面端口](docs/GT.md)、[Qz 三阶段进度](docs/Qz.md)可用来定位建造和装机问题。
- [多机位截图](scenarios/client/camera.py)、[单端重连与双人库存时间线](docs/Client.md)分别提供画面和交互证据。云端可先[估算运行所需内存](docs/Cloud.md)。

## 先试一个箱子

普通逻辑回归不需要客户端。先按交付单在授权机器创建可写的全新平坦测试副本。下面在与专服同机的终端执行，`MTB_ROOT` 指向该副本的 `mtb/` 交换目录。若用发布包，可将两个 wheel 安装到独立 Python 3.11+ 环境。

```sh
python3 -m pip install --no-index --find-links wheels minetestbridge-mcp==1.0.0
python3 -m mtb status
python3 -m mtb run scenarios/actors/box-reload.json --fresh --wait 90
```

这个用例由服务端角色放箱、转移物品、卸载并重读。`--fresh` 每次分配新运行号，仅用于新实验。已有回执时用原 `taskId` 查询。检查 `FINISHED / PASS`、11 条断言、一次转移确认以及 `runs/<taskId>/report.md`。另外可用 MCP 先查 `mtb_status`，再将 `scenarios/acceptance.json` 绑定到当前会话交给 `mtb_run`，看库存和缺块坐标。无独立预期的探索只记录 `OBSERVED`。

## 选择运行方式

- **0 个客户端**　方块、NBT、库存、服务端角色、权限、原生蓝图、机器字段和 GT 观察。见 [角色](docs/Actors.md)、[蓝图](docs/Blueprint.md) 和 [GT](docs/GT.md)。
- **1 个客户端**　真实回环登录、容器和槽位同步、GUI 及指定机位 PNG、帧时、Qz 正式投影与施工。见 [客户端](docs/Client.md)、[GT 电炉 UI](docs/GT-Client.md) 和 [Qz](docs/Qz.md)。
- **2 个客户端**　两个独立游戏进程和身份，同时开箱、争抢一件物品、比较双端库存。多人在线拒绝截图。GTNH 有过同步不一致，须保留失败记录。

写入默认关闭。仅使用独立 `MTB_Test` 回环专服和专用白名单，操作者需接受 [Minecraft EULA](https://aka.ms/MinecraftEULA)。云端运行时 SDK/MCP 与游戏在同机，控制端经已有授权通道取回结果。本项目不提供公开网络服务。禁止接入个人存档、真实生产服、凭据或未授权的外部任务。

MTB 代码使用 [LGPL-3.0](LICENSE)，配套 [GPL-3.0](COPYING)。游戏、上游模组、私有卡片和原始证据分开管理。
