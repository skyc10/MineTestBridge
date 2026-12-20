# MineTestBridge 0.1.0 · M4 联调交付清单

本清单对应 [ROADMAP.md](ROADMAP.md) 的 M4 退出条件与 `private/MTB-v1` 首次移交要求，供 BioTech 开发会话及独立复测使用。仓库与发行物均不包含游戏本体、整合包、依赖二进制、私有卡片、账号凭据或存档。

## 1. 发行组件与构建指纹

- **协议版本**：`MTB 1.0`（`protocol/actions.json` 共 69 项受限动作）
- **目标平台**：Minecraft `1.7.10` / Forge `10.13.4.1614`（SRG `stable_12`，Java 8 字节码 `52.0`）
- **开源许可**：GNU LGPL-3.0（[LICENSE](../LICENSE) / [COPYING](../COPYING)）
- **基线构建工具链**：JDK `17.0.19`（`javac --release 8 -proc:none`）、Python `3.12.10`（Windows）/ `3.13`（Linux CT 112）

| 成品 JAR（`dist/`） | 角色与边界 | 安装位置 | SHA-256（`gemini` 构建） |
| :--- | :--- | :--- | :--- |
| `MineTestBridge-0.1.0.jar` | 核心框架 + Forge 1.7.10 专服平台（无渲染/GT/Qz/业务类） | 仅隔离专服 `mods/` | `7ee9943f89b70a47e1a7a100ab6bb5f446edbd5e0e7e60291769e6982754dc42` |
| `mtb_sample-0.1.0.jar` | 外部插件 SPI 示范（熔炉字段与自定义观察注册） | 隔离专服 `mods/`（可选） | `823968b6ce406ae2aa048bc250a64e8e9a17f9bf8bddddb68659802de4ecd04d` |
| `mtb_client-0.1.0.jar` | 同机回环双端客户端桥、GUI 观察、截图与帧时采样 | 隔离专服 + 客户端 `mods/`（可选） | `91196be6c397dc0e9b02230f6324723c1bc8108998f50cc1a73c1fcbc86d52cf` |
| `mtb_gt-0.1.0.jar` | GTNH 2.9.3（GT5U `5.09.54.279`）只读观察与受限夹具 | 隔离专服 `mods/`（可选） | `bb7a658db1acc52ae47168cef03a8c73187d739f176d1c103ab2be504099e769` |
| `mtb_gtclient-0.1.0.jar` | GTNH 2.9.3 LV 电炉 ModularUI2 面板与外观配对取证 | 隔离专服 + 客户端 `mods/`（可选） | `fc70aa68a152822e0a75ddd6f4ab4fecc432bea3e59188427179c298bd4857ee` |
| `mtb_qz-0.1.0.jar` | Qz Architect `0.1.0-beta3` 正式投影、补料、施工与重进复核 | 隔离专服 + 客户端 `mods/`（可选） | `0d62e4e13d88c7c20d4a868645c4a6579321560637b9b9ef1fc6caa06f60b43c` |

> 注：以上 SHA-256 由 `python -B tools/build.py --with all` 生成并通过 `tools/check.py --with-fixtures` 字节码、SRG 与来源摘要校验。如源码有后续提交，请以对应提交重跑 `tools/check.py` 产出的 JSON 审计记录为准。

## 2. 从空目录安装、最小复跑与卸载

### 2.1 离线构建与自检（无需游戏进程）

```powershell
python -B tools/contract.py --check
python -B tools/build.py --with all
python -B tools/check.py --out build/offline-check.json
# 如本机备有私有交接样本 private/MTB-v1/fixtures 与 .local/qz 宿主包，追加：
python -B tools/check.py --out build/offline-check-fixtures.json --reuse --with-fixtures
```

### 2.2 全新隔离专服初始化、最小箱子回路与卸载

启动前须确认操作者已接受 [Minecraft EULA](https://aka.ms/MinecraftEULA)，并使用本地已获授权的官方 GTNH 2.9.3 Java 17–26 专服包（SHA-256 `72f78c55df7fd0fb001e0125e127b5675b6400a2993f2626b7878a8de845b24f`）。

```powershell
# 1. 从空目录初始化仅监听 127.0.0.1 的隔离 Forge 专服（启用写入需显式传 --allow-writes）
$S = 'runtime/m4-forge'
python -B tools/instance.py init $S --pack .local/gtnh.zip --profile forge --port 25760 --eula-accepted --allow-writes --jar dist/MineTestBridge-0.1.0.jar --jar dist/mtb_sample-0.1.0.jar

# 2. 启动隔离专服（默认关闭写入；写回归显式传 --writes）
python -B tools/instance.py serve $S --java 'C:/MTB-JDK8/bin/java.exe' --writes

# 3. 另开控制终端，验证握手、箱子转移、去重、越界拒绝与卸载重读
$env:PYTHONPATH = (Resolve-Path sdk-python).Path
$env:MTB_ROOT = (Resolve-Path "$S/mtb").Path
python -B -m mtb status
python -B -m mtb run scenarios/box.json --fresh --wait 90
python -B -m mtb run scenarios/actors/box-reload.json --fresh --wait 90
python -B -m mtb run scenarios/sample/furnace.json --fresh --wait 90

# 4. 优雅保存并停服（确认 supervisor/last-stop.json 中 clean=true）
python -B tools/instance.py stop $S

# 5. 快照与隔离恢复
python -B tools/instance.py snapshot $S --out runtime/snapshots/m4-snap
python -B tools/instance.py init runtime/m4-restored --pack .local/gtnh.zip --profile forge --port 25761 --eula-accepted --allow-writes --restore runtime/snapshots/m4-snap --jar dist/MineTestBridge-0.1.0.jar

# 6. 卸载：停服后直接移除 mods/ 下的 MTB JAR 与对应 JVM 参数即可。MTB 不注册自定义方块、物品或世界持久化数据。
```

更多专题部署说明：
- SDK 与 stdio MCP：[SDK.md](SDK.md)（配置样例 [codex.example.toml](../mcp-server/codex.example.toml)）
- 模拟角色与库存守恒：[Actors.md](Actors.md)
- 原生蓝图建造与 BioTech B3/B5 导出：[Blueprint.md](Blueprint.md)
- 同机单/双客户端与核显取证：[Client.md](Client.md)
- GTNH 专服观察与电炉 UI 适配：[GT.md](GT.md)、[GT-Client.md](GT-Client.md)
- Qz Architect 正式施工适配：[Qz.md](Qz.md)

## 3. 外部插件 SPI 接入方式（无需修改核心）

1. **专服侧适配器**：实现 `mtb.forge.ForgeAdapter`，在模组初始化阶段调用 `mtb.forge.Adapters.register(name, version, supplier, ops...)` 注册自定义动作，通过 `mtb.forge.MachineFields` 注册只读机器字段探针。示范见 [SampleMod.java](../adapters/sample/src/main/java/mtb/sample/SampleMod.java) 与 [GtModule.java](../adapters/gt/src/main/java/mtb/gt/GtModule.java)。
2. **客户端侧适配器**：实现 `mtb.client.api.ClientAction`，在物理客户端调用 `mtb.client.api.ClientExtensions.register(name, supplier, ops...)`，专服侧通过 `mtb.client.server.ClientRelay` 下发受限请求并独立核对服务端状态。示范见 [GtClientMod.java](../adapters/gt-client/src/main/java/mtb/gtclient/GtClientMod.java)。
3. **契约约束**：动作名必须为带命名空间的点分名称；未安装适配器时，对应动作不可出现在 `status.json` 的 `capabilities` 中，且提交该动作必须返回 `REJECTED / UNSUPPORTED`。

## 4. 已测矩阵（离线 / 实机 / 未覆盖分列）

| 验收维度 | 离线检查 | 实机验证（CT 112 / 本地） | 未覆盖或受限项 |
| :--- | :--- | :--- | :--- |
| M0 契约、预算、非法输入、跨语言一致性 | `tools/check.py --with-fixtures` PASS（40 跨语言向量、120 核心断言、49 场景模板、Java 8 字节码边界） | CT 112 `baseline` 50 项含非法 op/越界/旧会话/格式错误/路径穿越全部拦截 | — |
| M1 Forge 专服、重混淆 JAR、放箱/转移/卸载重读/去重 | `actor-runtime` 30 预期拒绝、C0E/S32 回执；`ops` 8/8（Linux 0 skipped） | `baseline`（`box-reload`、`box-readback`、`transfer-001`、`unloaded`）与 `restored` 快照恢复全 PASS | 非 1.7.10 加载器 |
| M2 stdio MCP、Python SDK、双角色争抢、取消/超时/复现 | `tests/python` 53/53 PASS；Linux 官方 MCP Python SDK `1.30.0 / 2025-11-25 / 9 tools OK` | `baseline`（`race`、`race-denied`、`teams`、`teams-after`、`baseline-mcp.all`、`baseline-mcp.cancel`、`timeout`）与 `restored.reproduced` 全 PASS | — |
| M3 原生建造、独立扫描、19 卡离线与 Qz 正式路径 | 19 卡交接 `handoff`、Qz `beta2`/`beta3` 5,899,164 格 0 差异、141,579,936 坐标变换全 PASS；`blueprint` 21/21、`qz` 37/37 | `baseline` B3 四向 & B5-west build/verify PASS；`cloud-T07`（464,373 格 0 差）与 `cloud-C02`（521,721 格 0 差）通过 `audit.py` | 全部 19 卡（含 A09 巨构）全量实机 Qz 矩阵留待 M6 独立排队 |
| M4 SPI、快照恢复、GTNH 基线、单端 GUI 与外观取证 | `gt` / `gt-client`（46 离线检查 + 5 单测 + SRG 校验）、`mtb_sample` 打包校验全 PASS | `gtboot04`（`gtbase.fixtures`/`reload`、`capture`、`empty-hand`、`furnace` 26 断言、`stage`、`relogin`）与 `p630-02`（Intel P630 硬件渲染）通过 `evidence.py` | GTNH `gtboot04.relogin` 缺少同实例干净前序 `chest` 任务配对（因首轮 `gtboot01.chest` 遇出生任务书阻塞） |
| M5 真实双端联机并发、团队与 GUI 矩阵 | `client` 192 离线检查 + 28 Python 单测（含点击诊断向下兼容与反例） | 纯 Forge `duoforge01`、`duoforge02c` 与 GTNH `duogt04` 双端 4 项联合审计均 PASS（`duoforge02c` 实测 `slotCanTake=true`、`duogt04` 实测 `slotCanTake=false`）；GTNH 单端电炉 UI 26 断言 PASS | GTNH `parallel-race` 在同刻到达窗口（`duogt03`）会触发真实 `CLIENT_DESYNC`（BogoSorter 1.3.57 `SetCanTakeStack` 默认 `false` + Hodgepodge + 原版 `isChangingQuantityOnly`，见 [ct112-2026-12-21.md](tests/ct112-2026-12-21.md)）；业务真机/订单/团队由 BioTech 会话承接 |

## 5. BioTech 联调交接指引

1. 在 BioTech 开发会话先按 `private/MTB-v1/03-BioTech联调.md` 执行 `check_inputs.py --repo <BioTech> --ref <SHA>` 固定可信提交。
2. 先用 `MineTestBridge-0.1.0.jar` 跑通 B0 通用链路（无 Qz、无 GT）确认环境干净。
3. 使用 `adapters/blueprint/biotech_inputs.py` 导出 B3 四向角色表与 B5 留空联合台方案，由 BioTech 侧测试插件按 `ForgeAdapter` SPI 接入真实机器放置、成型与订单断言（正式 BioTech JAR 不依赖 MTB 或 Qz）。
4. 涉及 GTNH 2.9.3 双端并发 GUI 测试时，留意 `duogt03`/`duogt04` 记录的 BogoSorter `SetCanTakeStack` 已知整合包边界；切勿在测试框架中反射修改第三方模组状态掩盖同步差异。
