# 开发与验证记录

## 2026-12-20 · M0 启动

在空目录初始化独立仓库。保留交接包副本于被忽略的 private/MTB-v1。使用 Python 3.12.10 和 JDK 17.0.19 执行以下命令。

```powershell
python -B private/MTB-v1/check_inputs.py
python -B private/MTB-v1/check_inputs.py --repo D:/BioTech-Dev --ref f9321bb279e2616a032500060c60f04a387d8107
```

19 张原卡摘要、370,102 个实体位置、联合台内 125 个位置、独立 Java 基准四向共 500 格相符。这一步只验证离线输入。GTNH 2.9.3 Java 17–26 服务端 ZIP 已比对 SHA-256 72f78c55df7fd0fb001e0125e127b5675b6400a2993f2626b7878a8de845b24f。操作者已确认接受 EULA，仅允许本项目隔离副本。

## 2026-12-21 · M0b–M4 交付收口、点击诊断增强与 CT 112 实机复测（`gemini` 分支）

### 1. 代码与契约更新
- 在 [GameAction.java](client/forge1710/src/main/java/mtb/client/visual/GameAction.java) 的 `client.transfer` 与 `client.sharedSlot` 中，通过纯原版 API（`Slot.canTakeStack` 与 `PlayerControllerMP.windowClick` 返回值）新增记录 `slotCanTake`、`clickReturnedStack` 及点击当刻 `immediateCounts`，不引入任何第三方模组依赖或反射。
- 同步更新 [evidence.py](tests/client/evidence.py) 与 [test_evidence.py](tests/client/test_evidence.py)，对新增诊断字段提供向下兼容的类型校验与反例测试。
- 补充 [M4 交付单](docs/DELIVERY-M4.md)、[CT 112 实测汇总](docs/tests/ct112-2026-12-21.md)，同步更新 [Client.md](docs/Client.md)、[ROADMAP.md](docs/ROADMAP.md) 与 [README.md](README.md)。

### 2. 全量构建与离线校验
- Windows（Python `3.12.10` / `javac 17.0.19`）执行 `python -B tools/check.py --out build/offline-check-gemini-rebuilt.json --with-fixtures`：全部 `PASS`（77.5 s）。
  - 协议：`MTB 1.0` 69 项动作，49 份场景模板，40 跨语言向量，120 核心断言。
  - 单测：`python` 53/53、`ops` 8/8（Windows 1 skipped，Linux 8/8 0 skipped）、`blueprint` 21/21、`qz` 37/37、`client` 192 检查 + 28/28、`gt` OK、`gt-client` 46 检查 + 5/5、`actor-runtime` OK。
  - 私有交接与 Qz 离线核对：`handoff`、`decode-beta2`、`decode-beta3`（19 张原卡 5,899,164 格 0 差）及 `transforms`（141,579,936 次坐标变换）全部 `PASS`。
  - 重混淆字节码验证：`dist/mtb_client-0.1.0.jar` 中 `Slot.canTakeStack` 已正确映射为 `func_82869_a`，`PlayerControllerMP.windowClick` 映射为 `func_78753_a`。
- CT 112 Linux 侧额外验证：
  - `tests/ops/test_supervisor.py`：8/8 `OK`（0 skipped，含 symlink 拒绝测试）。
  - `tests/python/check_mcp_sdk.py`：`MCP Python 1.30.0 / 2025-11-25 / 9 tools OK (offline transport only)`。
  - 独立离线证据审计器：`tests/client/evidence.py`（`p630-02`、`duoforge01`、`duoforge02c`、`duogt04`、`gtboot04`）、`tests/gt-client/evidence.py`（`gtboot04.furnace` 26 断言）、`scenarios/qz/audit.py`（`cloud-T07` 464,373 格、`cloud-C02` 521,721 格）均通过。

### 3. CT 112 云端实机对照验证（Intel UHD Graphics P630 + `/srv/biotech/runner/ci.lock`）
- **`duoforge02c`**（全新 Forge 1.7.10 双端实例 `duo02` + `pair2a`/`pair2b`，端口 25762，耗时 50 s）：全部 5 项匹配预期（`matched: true`, `clean: true`, `clientExit: 0`），4 项通过 `tests/client/evidence.py` 联合审计；`parallel-race` 实测双端 `slotCanTake: true`、`clickReturnedStack: true`、`immediateCounts: [1, 0]`、`predictedCounts: [1, 0]`。
- **`duogt04`**（全新 GTNH 2.9.3 双端实例 `duogt04` + `gt3a`/`gt3b`，端口 25764，耗时 6m57s）：全部 5 项匹配预期（`matched: true`, `clean: true`, `clientExit: 0`），4 项通过 `tests/client/evidence.py` 联合审计；同时 `parallel-race` 实测双端 `slotCanTake: false`、`clickReturnedStack: false`、`immediateCounts: [0, 1]`，与 `duogt03` 同刻 `CLIENT_DESYNC` 一起完整坐实 GTNH 2.9.3 中 BogoSorter 1.3.57 (`ShortcutHandler.SetCanTakeStack` 默认 `false`) + Hodgepodge 2.7.229 + 原版 `isChangingQuantityOnly` 的同刻幽灵物品竞态缺陷。详细分析见 [docs/tests/ct112-2026-12-21.md](docs/tests/ct112-2026-12-21.md)。

### 4. 已知边界与下一步
- GTNH 2.9.3 双端 `parallel-race` 保留严格 `CLIENT_DESYNC` 检查，不做反射绕过；跨刻可达 PASS（`duogt04`），同刻暴露幽灵物品（`duogt03`）。
- 官方正版在线登录、跨机连接、GTNH 干净前序 `chest` 配对重登、M5 业务真机/订单（交由 BioTech 会话）、M6 全 19 卡巨构实机与性能回归及 M7 第二平台仍列为未覆盖项。
