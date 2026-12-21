# 开发与验证记录

## 2026-12-20 · M0 启动

在空目录初始化独立仓库。保留交接包副本于被忽略的 private/MTB-v1。使用 Python 3.12.10 和 JDK 17.0.19 执行以下命令。

```powershell
python -B private/MTB-v1/check_inputs.py
python -B private/MTB-v1/check_inputs.py --repo D:/BioTech-Dev --ref f9321bb279e2616a032500060c60f04a387d8107
```

19 张原卡摘要、370,102 个实体位置、联合台内 125 个位置、独立 Java 基准四向共 500 格相符。这一步只验证离线输入。GTNH 2.9.3 Java 17–26 服务端 ZIP 已比对 SHA-256 72f78c55df7fd0fb001e0125e127b5675b6400a2993f2626b7878a8de845b24f。操作者已确认接受 EULA，仅允许本项目隔离副本。

## 2026-12-20 至 21 · 历史开发实测

- M0–M2 已具备 Java 8 核心、Forge 专服、Python SDK 和 stdio MCP。CT 112 的 `baseline` 专服回归覆盖 24 个通用场景、7 份直接提交的守卫输入、原位未写复核和 7 项角色边界。官方 MCP SDK 1.30.0 以 9 工具做过实机互操作，`baseline-mcp.all` 有 10 条断言。专服冷恢复 `restored` 后读取箱子、方块实体和留空台，在新会话重现故意失败的 [872,80,872]。
- M3 私有 v1 原生建造 19/19（219 条断言），冷恢复 19/19（190 条）。两版 Qz 阅读器各核对 5,899,164 格。Qz 正式施工历史审计选取 `qzset1`、`qzset2`、`cloud-T07` 和 `cloud-C02`，17/19 张通过，匹配 1,546,158 格，放置 124,756 件，515 条断言。C01、A09 未跑完。保留 [A02 帧时与 T07 近场中断](docs/Qz.md)。巨构不与小件共用性能阈值。
- M4 候选已实现外部字段 SPI、GT 观察、专服和 0/1/2 个回环客户端。P630 上有 GTNH 2.9.3 空载 LV 电炉、总线和仓体、容器、GUI 与外观图的证据。B3 四向净空、B5 西向留空台和重读通过，真机与订单留给 [BioTech 会话](docs/BioTech联调.md)。

## 2026-12-21 · 合入 gemini 分支

审查 `main@9b731e2` 至 `gemini@6424ef7` 的两个提交。保留 `ab4dff1` 在 `GameAction` 上使用原版 `Slot.canTakeStack` 与 `PlayerControllerMP.windowClick` 的诊断，记录返回值及当刻计数。补充单端和双端统一审计、完整字段组检查、`--require-diagnostics` 和两端点击时是否仍有物品的独立证据。

`build/offline-check-gemini-rebuilt.json` 记录此前 49 个模板、40 个跨语言向量、19 张私有样本和 141,579,936 次位置判定。Windows 的符号链接用例跳过 1 项，Linux 曾补跑。归档 `duoforge02c` 和 `duogt04` 两轮的 5 份客户端记录分别通过新版严格审计。`duogt03` 在第 200 个客户端 tick 仍有槽位差异，见 [云端记录](docs/tests/ct112-2026-12-21.md)。未追踪原版包处理时序，撤下对具体模组和同刻因果的确定性结论。

修正 `snapshot` 命令与旧成品来源说明。重新构建时必须在干净的源提交上生成新摘要。用户指定后续测试由 Gemini 执行。提供 [完整复测单](docs/tests/Gemini-复测任务.md)，此次合并不新增实机运行，不用旧结果代替新包的 M4 验收。

## 2026-12-21 · 固定 M4 候选来源

增加 [离线成包与校验](docs/Build.md)、[69 项 API](docs/API.md)、[云端运行说明](docs/Cloud.md) 和 [BioTech 联调单](docs/BioTech联调.md)。六个 JAR 记录来源提交和工作树状态，两个 wheel 核对源码与动作表。发行 ZIP 内的 `RELEASE.json` 和 `SHA256SUMS` 供复测方锁定同一批输入。保留旧开发版成品以便追查。CT 112 本次连接预检时可见 14 GiB，双端负载要重新评估。此处未启动游戏。

## 2026-12-21 · 并行开发版

从 `e583e6e999ff` 建立独立的 `mtb/next` 与六个模块工作树。该提交作为交给 Gemini 的 M4 联调基准版本固定保留。后续变更需要独立的复测证据。

- 新增范围、差值、总量断言，逐刻多字段观察和连续稳定等待。数值用精确十进制比较，缺字段、读数类型错误与不符合预期分开记录。SDK、服务端及 Schema 同步校验，API 动作清单与源码对照。
- 核心 71 组跨语言向量、181 项离线检查、旧 SDK 53 项单测通过。此时主包和示例插件已构建，52 份静态场景输入有效。新增 [箱子守恒](scenarios/world/conservation.json)、[熔炉时间线](scenarios/sample/series.json) 与 [超时负例](scenarios/sample/series-timeout.json) 待在新副本按实机清单复测。
