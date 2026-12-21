# BioTech 0.2.0-preview.1 设备手册联调

[公开预发布版](https://github.com/skyc10/BioTech/releases/tag/v0.2.0-preview.1)的普通生产 JAR 是被测对象。可选适配器 `mtb_biotech` 在 GTNH 2.9.3 的隔离专服和客户端上通过配对玩家验证设备手册。只适用于无额外书稿的新测试副本。默认手册的 15 阶段、EV 装配图和当前进度由 BioTech 决定。适配器只读取玩家已收到的公开设备手册页，不加载或解析个人记录、未显示的书稿或存档。

## 安装与执行

| 目标 | 往全新的 mods 目录添加 |
| --- | --- |
| 专服 | `MineTestBridge-0.5.0.jar`、`mtb_client-0.5.0.jar`、`mtb_biotech-0.5.0.jar`、`biotech-0.2.0-preview.1.jar` |
| 客户端 | 同一份 `mtb_client-0.5.0.jar`、`mtb_biotech-0.5.0.jar`、`biotech-0.2.0-preview.1.jar` |

生产 JAR SHA-256 为 `6665ab1d5ee7d9f8365c58de21a56fce446f262b1a8720c4bb32a7c3f28b220e`，公开 ZIP SHA-256 为 `0bbd0552c51ea20482b09c5fc92116429dcde0c20ebc743db3b2e9449476804f`。两端都要核对。MTB 不分发 BioTech、游戏及整合包。适配器编译使用主包、客户端接口、Forge 和 [ModularUI2 固定版本](GT.md) 的公共 API，不编译或嵌入 BioTech 代码。构建脚本复用 GT 开发依赖校验，需按[构建说明](Build.md)准备锁定的开发依赖。

```sh
python3 -B tools/build.py --with biotech
python3 -B tests/biotech/check.py --jar dist/mtb_biotech-0.5.0.jar
```

以下为授权的 Linux 私有双端层示例。先依[云端说明](Cloud.md)配置内存、共享调度锁、渲染环境与合法客户端缓存。仅限已接受 EULA 的操作者。S、C 是新独立目录，PACK、CLIENT_PACK 分别为原装专服和 MultiMC 客户端包，BIO 是已核验生产 JAR，MC 为已校验的本地游戏资源缓存，LOCK、J21、VGL 指向既有调度锁、Java 21 和 VirtualGL 包装器。保留专用身份 viewer 的隐藏聊天、单人连接和回环限制，勿在运行期间手动干预。

```bash
set -eu
umask 077
VIEW=dist/mtb_client-0.5.0.jar
BOOK=dist/mtb_biotech-0.5.0.jar
HASH=6665ab1d5ee7d9f8365c58de21a56fce446f262b1a8720c4bb32a7c3f28b220e
echo "$HASH  $BIO" | sha256sum -c
python3 -B tools/instance.py init "$S" --profile gtnh --pack "$PACK" --port 25881 --allow-writes --eula-accepted \
  --jar dist/MineTestBridge-0.5.0.jar --jar "$VIEW" --jar "$BOOK" --jar "$BIO"
python3 -B tests/client/pair.py pair --server "$S" --offline-test-user
python3 -B tests/client/pair.py prepare --platform linux --cache "$MC" --game "$C" --pack "$CLIENT_PACK"
python3 -B tests/client/pair.py check --game "$C"
cp -- "$VIEW" "$BOOK" "$BIO" "$C/mods/"
for folder in "$S" "$C"; do echo "$HASH  $folder/mods/$(basename "$BIO")" | sha256sum -c; done
python3 -B tools/cloud.py --lock "$LOCK" --server "$S" --game "$C" --java "$J21" --writes --allow-actions \
  --allow-capture --reserve-mib 1536 --vglrun "$VGL" --renderer 'UHD Graphics P630' --run-id book \
  --case scenarios/biotech/manual.json --case scenarios/biotech/tour.json
python3 -B tests/biotech/evidence.py --root "$S/mtb" --run-id book
```

Windows 私有副本按[客户端配置](Client.md)分别准备两个目录，改用 `lab.py` 并去掉 Linux 专用锁、VirtualGL 和平台参数。只做逻辑短测时去掉 `--allow-capture` 和第二个用例，保留第一个用例和原始报告。末行复核脚本专用于两份用例均已执行的完整归档。

## 动作和检查点

| 动作 | 操作与证据 |
| --- | --- |
| `biotech.open` | 只接受一个具备写权限的 `real_client`。检查在线人数、白名单、空手、空光标、无窗口、固定命令归属及玩家权限。客户端只发送一次固定的 `/biobook`。服务端和客户端核对同一窗口号、面板、槽数与当前页。 |
| `biotech.inspect` | 在同一任务刚打开的手册内比对当前页。可选 `capture` 为本任务上一步或之前的 GUI 截图步骤 ID，须与当前页、窗口及实际回执相符。 |
| `biotech.turn` | 必填 `button`，只认 `next`、`previous`、`current`、`diagram`。查找当前手册指定位置、尺寸相符且可用的唯一 MUI2 按钮，调用其正常左键回调。每次仅点击一次，等待服务器返回新的同步页。每个任务最多 32 次。 |
| `biotech.close` | 只关闭本任务已确认的同号手册，会合两端关窗结果。失去连接或窗体变化时保留现场。 |

原版 1.7.10 在隐藏聊天时拒绝所有斜杠命令。客户端仅在发送固定手册命令的同一次游戏线程调用内临时同步为 SYSTEM，随后在 finally 中还原 HIDDEN。两端均核查隐藏状态。该动作不会保存游戏设置，不读聊天内容，也不接受传入命令。手册由生产模组依据正常玩家身份打开。按钮动作能证明正常回调和联网同步路径，无法证明物理鼠标热区、输入焦点或人眼可见性。

[首测](../scenarios/biotech/manual.json)不需要截图，15 个断言核对全新队伍的首个 ULV 设备页、导航、尺寸和关窗。版本不符时该端不注册操作。未知面板、相册和非公开设备手册内容会被拒绝。只记录当前公开页的显示字段和摘要，不在回执中保存原始翻页令牌。

[巡检](../scenarios/biotech/tour.json)含 42 个断言。在 `[472,95,472]` 空位准备一块石头作为截图机位支撑，测试玩家站在上一格。依次检查 15 页、EV 操作说明与装配图往返、末页、后退和当前进度。全程使用现有 `client.capture` 单人隐私规则，每张 PNG 前后重新读取同一手册的同步页。文件位于 `mtb/runs/book.tour/visual/`，对应 `start.png`、`ev.png`、`assembly.png` 和 `lastPage.png`。需观察中文字体、图文遮挡、滚动与截断。已有进度的服务器不会符合新队伍的预期。再次测试请用新副本，勿从未完成步骤自动重发。

[离线复核](../tests/biotech/evidence.py)不会启动游戏。它校验场景原文、会话、逐步事件、断言、两端回执、PNG 摘要及格式，并依照公开测试说明逐格比较 EV 南向五层装配图的文本替代数据。`CONSISTENT` 仅对应这些证据。视觉检查、实际建造、生产、物料守恒、单人内置服务器及长期存档需另测。保留 `supervisor/lab-book/lab.json` 和 `last-stop.json`，核对退出码、正常保存、双端摘要和渲染器。
