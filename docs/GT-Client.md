# GTNH 电炉外观与 ModularUI2 窗口

`mtb_gtclient` 是可选的双端观察适配器，面向 GTNH 2.9.3 中的空载 LV 电炉。用真实配对客户端右击开窗，读取 ModularUI2 主面板，在同一任务里把指定窗口的 PNG 与服务端三次 `gt.read` 配对，再关窗复查。只做机器数据或配方探索时，使用 [GT 专服适配器](GT.md) 即可。一般世界与箱子截图见 [客户端说明](Client.md)。

## 准备独立实例

两端均用未改动的官方 GTNH 2.9.3 Java 17–26 发行包和相同构建的 MTB 组件。客户端另需本机获授权的 Minecraft 资源和库缓存，具体校验见 [客户端说明](Client.md)。使用新的同机回环副本和专用测试身份 `viewer`。只有已接受 [Minecraft EULA](https://aka.ms/MinecraftEULA) 时才使用下面的初始化参数。不要指向个人游戏目录、已有实例或远程服务。

| 位置 | 安装到独立副本的 mods 目录 |
| --- | --- |
| 隔离专服 | `MineTestBridge-1.0.0.jar`、`mtb_gt-1.0.0.jar`、`mtb_client-1.0.0.jar`、`mtb_gtclient-1.0.0.jar` |
| 隔离客户端 | `mtb_client-1.0.0.jar`、`mtb_gtclient-1.0.0.jar` |

本插件通过 Forge 分侧代理加载。要求 GT5U `5.09.54.279`、ModularUI2 `2.3.99-1.7.10`、MTB 对应组件 `1.0.0`。版本不符时该端不注册操作。主模组不解析 GT 或渲染类。服务器能力表只证明服务端已注册，实际操作仍需客户端确认。

在源码目录的 `.local/deps/` 准备 [基础依赖](../tools/deps.lock.json)，另需 [GT 锁定清单](../adapters/gt/deps.py) 中三份开发 JAR。缺少 GT 依赖时可先执行 `python -B adapters/gt/deps.py --fetch --pack .local/gtnh.zip`，校验 SHA-256。GT5U、GTNHLib 和 ModularUI2 固定标签使用 LGPL-3.0，链接见 [GT 许可核对](GT.md)。开发 JAR 不打入适配器，也不装到游戏。

```powershell
python -B tools/build.py --with gtclient
python -B tools/contract.py --check
python -B tests/gt-client/check.py --jar dist/mtb_gtclient-1.0.0.jar
```

下例按 Windows PowerShell 编写。路径替换为获授权的原始服务端 ZIP、MultiMC ZIP、库缓存和 Java 21 可执行文件。第一终端创建新目录，在首次启动前配置仅限本机离线测试的白名单，并启动专服。专服常规 GT 观察无需开启 `--gt-fixtures`，只有放置新电炉时才用这个开关。

```powershell
$S = 'runtime/gtview-server'
$C = 'runtime/gtview-client'
$J = 'C:/MTB-JDK21/bin/java.exe'
python -B tools/instance.py init $S --profile gtnh --pack .local/gtnh.zip --port 25746 --eula-accepted --allow-writes --jar dist/MineTestBridge-1.0.0.jar --jar dist/mtb_gt-1.0.0.jar --jar dist/mtb_client-1.0.0.jar --jar dist/mtb_gtclient-1.0.0.jar
python -B tests/client/pair.py pair --server $S --offline-test-user
python -B tests/client/pair.py prepare --game $C --pack .local/gtnh-multimc.zip --cache 'C:/licensed-cache'
python -B tests/client/pair.py check --game $C
Copy-Item -LiteralPath 'dist/mtb_client-1.0.0.jar','dist/mtb_gtclient-1.0.0.jar' -Destination "$C/mods/"
python -B tools/instance.py serve $S --java $J --writes --gt-fixtures
```

专服 `READY` 后在第二终端启动配套客户端。截图需独立授权。专用启动器隐藏聊天，不读取桌面或模拟键鼠。保持第一人称、无其他窗口、无调试信息、无玩家列表，只有该测试用户在线。运行期间不要手动操作客户端。重启同一专服后重新执行 `launch` 以绑定新的世界会话，首次配置白名单用的 `pair` 只执行一次。

```powershell
python -B tests/client/pair.py launch --server runtime/gtview-server --game runtime/gtview-client --java 'C:/MTB-JDK21/bin/java.exe' --allow-actions --allow-capture
```

## 一次提交并复核证据

确认客户端登录后在控制终端运行。脚本首先检查所有选定场景的协议、会话、角色权限和服务端能力，再依次提交。每个步骤按真实 tick 推进，不补造中断的截图或点击。

```powershell
$env:MTB_ROOT = (Resolve-Path runtime/gtview-server/mtb).Path
python -B tests/gt-client/live.py --run-id gtview
python -B tests/gt-client/evidence.py "$env:MTB_ROOT/runs/gtview.furnace"
python -B tools/instance.py stop runtime/gtview-server
```

- 全新世界使用上方命令。若已完成 [GT 夹具场景](../scenarios/gt/fixtures.json)，首次拍摄在 `live.py` 后追加 `--existing`，复用同位置的电炉。
- 机位已经准备妥当时只执行 `python -B tests/gt-client/live.py --run-id gtview2 --prepared`。每次独立试验使用新的运行编号。同一会话发送相同编号和输入会复用原始结果。
- `setup` 或 `stage` 中断时先查已确认步骤和实际坐标。脚本不清空区域，不会重放已被占用的方块。批量重复搭建宜从干净快照恢复。
- 结束后保留完整 `mtb/runs/<taskId>/` 层级供离线复核。正常停服、退出客户端后可从两端移除本插件。测试世界中的电炉仍依赖 GT。

| [场景](../scenarios/gt-client/) | 预期行为 |
| --- | --- |
| `setup` | `alice/server_actor` 经受限 `gt.fixture` 安装归属明确的 LV 电炉，位置 `[100,120,100]`，等待 30 刻。4 条断言检查名称、2,048 EU 容量、零储能和空闲。 |
| `stage` | 同一测试区块，检查已有电炉后在 `[100,119,97]`、`[97,119,100]`、`[98,119,98]` 放石头作机位支撑，`[100,118,100]` 放萤石辅助夜间照明。4 条断言。 |
| `furnace` | `viewer/real_client` 执行 54 步、26 条断言。自动选空手、准备机位、6 张外观、开窗、读取布局、1 张窗口截图、复核窗口及图像回执、关窗。开窗前、窗口内和关闭后均有服务端读数。 |
| `missing` | 把 `world.load` 当成基线。应在原坐标被 `GT_BASELINE` 拒绝，不发送右击。 |
| `unowned` | 另一任务未经开窗请求检查面板。应在原坐标被 `GT_WRONG_WINDOW` 拒绝，不拍照。 |

以上为场景预期。实际结果查看对应批次的 `summary.json`、`events.jsonl`、`report.md`、`visual/` 和测试记录。脚本核验这两次预期的 `BLOCKED`，不改写服务器判定。

## 接口与边界

[协议片段](../protocol/gtclient.json) 只接受世界坐标和同一任务中既有步骤的标识。不能传窗口号、文件路径、鼠标坐标、按钮编号、物品、能量或 NBT。场景可经 SDK 或 MCP `mtb_run` 提交，先使用当前 `worldSession` 和独立 `runId`。典型顺序见 [完整任务](../scenarios/gt-client/furnace.json)。

| 动作 | 输入、验证及输出 |
| --- | --- |
| `gtclient.open` | 必填 `at`、`reading`。后者为此前同坐标 `gt.read` 的步骤 ID，需从零开始读取全部槽位。专服检查空闲、零储能、空库存、既有归属、无覆盖板、视距、遮挡、区域权限和真实连接。客户端确认准星实际命中，检查 Forge 交互事件，调用一次 `PlayerControllerMP.onPlayerRightClick`。回执含双端窗口号、面板归属、名称及槽数。 |
| `gtclient.inspect` | 必填 `at`。只允许当前任务所开电炉的同步窗口。返回客户端主面板和已启用控件的有限结构。可选 `capture` 引用本任务此前 `client.capture` 的步骤 ID。专服比对窗口、时间范围、屏幕类、固定路径和 SHA-256 格式，返回 `server.captureSha256`。PNG 原始字节由 SDK 离线校验。 |
| `gtclient.close` | 必填 `at`。只有双端确认的同一窗口才由玩家调用 `closeScreen`。回执中的窗口号是刚关闭的窗口，后续 `client.gui` 再确认世界画面及服务端窗口号 0。 |

- `client.emptyHand` 仅选择现有空快捷槽，保留 GTNH 初始物品。九格已满时返回 `NO_EMPTY_HOTBAR`，不搬运、丢弃或清空库存。测试结束后角色停在最后机位并保留空手选择。截图临时改动的视角、FOV 与 HUD 设置会恢复。
- `client.view` 是获授权的机位传送。世界截图为从北面收窄 FOV 的 `detail`、广角 `wide`、西侧 `side`、斜视 `diagonal`、第三人称背面 `rear` 和正面 `front`。第三人称描述玩家视角，实体和其他机器可能遮挡画面。GT 基础机的 `gt.read.facing` 取 GT 底座输出方向，主纹理朝向需结合机器实现和画面判断。
- `layout.client` 和 `matched.client` 中的 `panelBounds` 与 `controls` 使用 GUI 坐标。最多遍历 256 个组件、返回 64 个控件，`truncated` 标记裁剪。只读公开可用的物品槽、流体槽、按钮、进度部件。非有限进度以 `NON_FINITE_PROGRESS` 标记。标题来自 `IMetaTileEntity.getLocalName()`，并非对实际像素进行识别。槽部件数可能和机器库存槽数、容器槽数不同。
- 不支持 MUI1、其他机器、覆盖板界面、代理窗口、任意按键、按钮点击、投料、通电和配方产出。单任务只开一次。若超时、取消或断线，检查已确认的事件。仅在仍能确认原窗口的情况下才尝试关闭，不推测未确认交互的结果。
- `evidence.py` 复查请求摘要、双端事件顺序、26 条断言、初末空槽选择、相机定位与拍摄时的双端位置和角度、三个 GT 快照、窗口与图片摘要。它调用 `Bridge.image` 校验固定路径、大小、SHA-256、像素尺寸、PNG 分块校验和与压缩数据。结构断言通过仍保留 `visualReview=REQUIRED`。材质、发光、文字排版、美观与真实生产能力均需独立验收。GUI 帧可能有 NEI、物品提示或其他模组叠层，仅在无私人内容的测试世界使用。

```python
from mtb import Bridge

bridge = Bridge()
gui = bridge.image("gtview.furnace", "gui")
print(gui.metadata)
print(bridge.report("gtview.furnace")["results"]["matched"]["client"]["controls"])
```

实现对照 [GT 开窗入口](https://github.com/GTNewHorizons/GT5-Unofficial/blob/5.09.54.279/src/main/java/gregtech/api/modularui2/MetaTileEntityGuiHandler.java)、[GT 基础机器](https://github.com/GTNewHorizons/GT5-Unofficial/blob/5.09.54.279/src/main/java/gregtech/api/metatileentity/implementations/MTEBasicMachine.java)、[MUI2 容器](https://github.com/GTNewHorizons/ModularUI2/blob/2.3.99-1.7.10/src/main/java/com/cleanroommc/modularui/screen/ModularContainer.java) 和 [MUI2 主屏幕](https://github.com/GTNewHorizons/ModularUI2/blob/2.3.99-1.7.10/src/main/java/com/cleanroommc/modularui/screen/ModularScreen.java)。
