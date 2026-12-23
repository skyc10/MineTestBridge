# MineTestBridge 1.0.0 · 正式版安装指南

**1.0.0 仅用于隔离联调，成品复验结果见 GitHub Release。** main 的首包 `0.1.0 / e583e6e999ff` 已通过 P0。当前版本以 `MineTestBridge-1.0.0-<提交前12位>.zip` 单独分发。按 [修订短测](tests/1.0.0-修订复测.md) 或 [全量命令](tests/Gemini-复测任务.md) 执行。[BioTech 联调单](BioTech联调.md) 仍锁定独立的 0.3.0，请勿套用本包。每一轮都要固定一份 ZIP，不能将多个开发期版本的结果相加当作该包通过。

## 成品与来源

发行包根目录有 `RELEASE.json`、`SHA256SUMS`、`dist/` 八个 JAR、`wheels/` 两个 Python 包，以及相应源码、启动器、示例、测试、协议、许可证和文档。外层 ZIP 摘要另存。旧版在 `9b731e2` 工作区内编译了未提交的 Java 改动，旧文档中以 `91196be6` 开头的客户端摘要只适用于历史双端批次。请以本包的来源提交和完整 SHA-256 为准。

| 文件 | 专服 | 每个配套客户端 | 用途与前提 |
| --- | --- | --- | --- |
| `MineTestBridge-1.0.0.jar` | 必装 | 不装 | 通用测试、角色、原生蓝图。可单独使用 |
| `mtb_time-1.0.0.jar` | 精简 Forge 或指定 GTNH 专服 | 不装 | 可选的 [有界整刻调度](TimeControl.md)，GTNH 只按[专用实验](TimeGT.md)组合，禁止客户端 |
| `mtb_sample-1.0.0.jar` | 可选 | 不装 | 独立熔炉观察字段示例 |
| `mtb_client-1.0.0.jar` | 配对时 | 配对时 | 视角、容器、截图和独立双端 |
| `mtb_gt-1.0.0.jar` | 可选 | 不装 | GT5U 5.09.54.279，只读查询。[新建空载或供电设备](GtPower.md)另需 `--gt-fixtures` |
| `mtb_gtclient-1.0.0.jar` | 可选 | 同装 | 需双端 client、专服 gt、完整 GTNH 2.9.3，LV 电炉面板 |
| `mtb_biotech-1.0.0.jar` | 可选 | 同装 | 需双端 client 与 BioTech 0.2.0-preview.1，仅用于[独立手册测试](BioTechManual.md) |
| `mtb_qz-1.0.0.jar` | 可选 | 同装 | 需双端 client、Qz 宿主 beta3 及 [上游依赖](Qz.md) |

仅安装所需组合。操作者自行提供合法游戏资源和整合包，核对 [构建说明](Build.md) 中的版本及来源。发行包不附游戏、私有样本、账号、存档或传输配置。

## 从空目录安装

已获授权的操作者在专属账户使用正常解压的全新目录，先核对外层 SHA-256，再在包根运行以下命令。Python 3.11+，示例为具有 pip 和 venv 的 Linux。CT 112 的无系统 pip 安装方法及重任务锁见 [复测单](tests/Gemini-复测任务.md)。不要在 CT 112 跳过共享锁直接跑游戏。

```sh
sha256sum -c SHA256SUMS
python3 -m venv .venv
.venv/bin/python -m pip install --no-index --find-links wheels minetestbridge-mcp==1.0.0
.venv/bin/mtb validate scenarios/acceptance.json
```

在已有私有工作根 `$W` 下选择尚不存在的 `$S`。`$PACK` 指向官方 GTNH 2.9.3 Java 17–26 专服 ZIP，精简模式只提取其中的原版、Forge 和库。`$JAVA8` 指向 Java 8 可执行文件。以下命令仅供已接受 [Minecraft EULA](https://aka.ms/MinecraftEULA) 的操作者执行。`$LOCK` 指向已存在的调度锁。使用私有回环的未占用高端口。

```sh
umask 077
S="$W/forge"
python3 -B tools/instance.py init "$S" --pack "$PACK" --profile forge --port 25801 --eula-accepted --allow-writes --jar dist/MineTestBridge-1.0.0.jar --jar dist/mtb_sample-1.0.0.jar
python3 -B tools/cloud.py --lock "$LOCK" --server "$S" --java "$JAVA8" --writes --run-id first --case scenarios/actors/box-reload.json --case scenarios/sample/furnace.json
python3 -B tools/instance.py snapshot "$S" "$W/cold"
python3 -B tools/instance.py init "$W/restored" --pack "$PACK" --profile forge --port 25802 --eula-accepted --allow-writes --restore "$W/cold" --jar dist/MineTestBridge-1.0.0.jar
python3 -B tools/cloud.py --lock "$LOCK" --server "$W/restored" --java "$JAVA8" --writes --run-id second --case scenarios/actors/box-readback.json
```

运行器等待 READY，提交场景，执行 `save-all` 和 `stop` 并校验正常退出。首次应通过 11 和 4 条断言，恢复后以新会话通过 4 条读回断言。每次查看 `supervisor/lab-<runId>/lab.json`、`supervisor/last-stop.json`、`mtb/runs/<taskId>/`。`snapshot` 的目标是第二个位置参数。恢复复制世界到新实例，重新配置模组、策略、白名单和依赖。不要在线覆盖世界。

## 接入、退出和卸载

- [SDK、CLI、MCP 和 Codex](SDK.md) 共用一个本机交换目录。[云端](Cloud.md) 可以把游戏进程都放在服务器上。手动使用 `instance.py serve` 时，在另一个终端用 `python3 -B tools/instance.py stop "$S"` 请求正常停服。
- 检查 `clean=true` 和全部客户端退出。先保留原始报告和冷快照，再从快照初始化不带任何 MTB JAR 的新兼容副本，使用 `serve --probe uninstalled` 验证普通专服可启动保存且不建立桥接队列。另验 disabled、refused、active。切勿移除存档所需的 GT 或其他业务模组。
- 不再使用时停止专用运行器，取消已配置的 Codex 条目，停止加载测试 JAR 和相关 `-Dmtb.*` 参数。测试产生的普通方块、物品和角色仍属于该世界。不要将测试副本并回个人世界。
- 外部只读字段可直接使用 [MachineFields](../platform/forge1710/src/main/java/mtb/forge/MachineFields.java)，示例见 [SampleMod](../adapters/sample/src/main/java/mtb/sample/SampleMod.java)。新增自定义动作还需同步受信任的协议目录和构建产物，详见 [API](API.md)。

## 证据和限制

[本轮离线记录](tests/next-2026-12-21.md) 说明契约、原版离线容器、19 张私有样本和历史数据重审覆盖范围。实际使用时请同时核对发行 ZIP 外部的成品检查 JSON 与安装报告，并索取对应实机报告。

[云端历史记录](tests/ct112-2026-12-21.md) 汇总 109 份报告。[Qz 记录](Qz.md) 包含 T07 初次中断和 A02 完工帧时尖峰。原生 19 张复验通过，Qz 正式施工历史审计 17 张通过，C01、A09 仍待测。GTNH 两次双端结果有差异，尚未确定原因。空载电炉和蓝图占位不证明 BioTech 成型、实际外部供电或订单。未覆盖官方在线账号、跨机客户端、第二平台。
