# 可选客户端与同机联调

`mtb_client-0.3.0.jar` 在隔离专服和客户端各装一份。主模组 `MineTestBridge-0.3.0.jar` 仅放专服。专服不解析渲染类。无额外联网端口，客户端通过游戏连接中的 Forge 频道接收专服审核过的动作。客户端无脚本解释器，仅接受固定操作和已注册扩展。若只需原生建造、区块读取、模拟角色或库存验证，可省略本组件。

专服和每个客户端各用独立的新目录，使用回环地址 127.0.0.1、同机私有文件系统、相同世界会话及对应的白名单 UUID。默认使用一个 `real_client` 角色 `viewer`，双人实例另有 `viewer2`。客户端按登录连接、用户名、UUID、服务器端口、会话、单调序号和一次性请求号检查消息。每次专服重启都要重新启动配套客户端，旧请求不会重发。混用其他玩家、集成服、远程服或个人存档会被拒绝。操作取消后结束新动作，已发送的原生交互包可能已经生效，应查看服务端实际库存再判断。不要在处理中断后直接重复转移。

## 从空目录准备

使用已有合法 Minecraft 安装的库与资源缓存，提供一个或多个仅作读取的根目录。每个根目录可含 `assets/indexes/1.7.10.json`、`assets/objects/` 或 `libraries/<Maven 路径>`。预装器只访问锁定的文件，不访问账号、启动器个人资料或存档。它把通过摘要核验的文件复制到全新测试目录，拒绝复用和覆盖已有目录。项目和发行包都不包含游戏、依赖二进制、整合包、私有卡片或账号。缺文件时按报出的相对路径从已授权缓存补齐，另选空目录重试。

- 基础 Forge 1.7.10 采用 10.13.4.1614、Java 8、LWJGL 2.9.4，Windows x64 为 49 项库，Linux x86_64 为 47 项。
- GTNH 2.9.3 另需官方 MultiMC Java 17–26 ZIP，SHA-256 为 `dab0362d995f99834b8a08ab97a5de416cb28e091acab49fd4defc2ac84581a1`。选用 JDK 17 或 21、LWJGL3ify 3.1.0，Windows 和 Linux 分别为 69、67 项库。
- 两种配置共用 686 条资源索引。库和资源索引按 [锁定清单](../tests/client/libraries.json) 的 SHA-256 校验，资源对象按官方索引的 SHA-1 校验。GTNH 原始 ZIP 中的两个俄语资源文件仅大小写不同，Windows 解压时只允许字节完全相同的冲突。
- 启动脚本仅支持专服策略授权的固定测试身份。在全新的本地回环专服上显式选用 `--offline-test-user` 后才配置测试身份和白名单，禁止复用到对外实例。测试走真实 Minecraft 客户端、Forge 消息和库存协议，可检查登录后的同步，不能据此判定官方账号认证或远端链路通过。普通账号需要使用合法启动器自行登录指定隔离实例，不要向 MTB 提供真实令牌。

### 依赖及许可核对

MTB 客户端通过外部依赖提供的 API 调用这些组件。以官方 Forge 10.13.4.1614 universal JAR 内的 `MinecraftForge-License.txt` 和 `LICENSE-fml.txt` 核对，该版本分别采用 Minecraft Forge Public Licence 1.0 与 LGPL 2.1 或更新版本。前者第 4 节允许调用 Forge 的派生代码独立许可，MCP 数据的再分发另受限制。

| 外部依赖 | 许可依据及范围 |
| --- | --- |
| Gson | Forge 使用 [2.2.4](https://repo.maven.apache.org/maven2/com/google/code/gson/gson/2.2.4/gson-2.2.4.pom)，GTNH 客户端使用 [2.10.1](https://repo.maven.apache.org/maven2/com/google/code/gson/gson/2.10.1/gson-2.10.1.pom)，均为 Apache-2.0。 |
| JInput | [2.0.5](https://repo.maven.apache.org/maven2/net/java/jinput/jinput/2.0.5/jinput-2.0.5.pom) 标注 BSD。 |
| LWJGL 2 | [2.9.3 父项目](https://repo.maven.apache.org/maven2/org/lwjgl/lwjgl/parent/2.9.3/parent-2.9.3.pom) 标注 BSD。实际使用 Minecraft 缓存内的 2.9.4-nightly-20150209，归档未附单独许可，沿用本地授权副本。 |
| LWJGL 3 | GTNH 使用 [3.4.3](https://repo.maven.apache.org/maven2/org/lwjgl/lwjgl/3.4.3/lwjgl-3.4.3.pom)，标注 BSD-3-Clause。原生库及整合包各自附带的第三方组件仍适用各自条款。 |

### 本地启动

以下命令在仓库或保持同布局的工具包根目录执行。服务端和客户端分别使用自己的目录，示例选 Forge。运行 `init` 前须已接受 [Minecraft EULA](https://aka.ms/MinecraftEULA)。指向合法的官方 2.9.3 Java 17–26 专服 ZIP，基础配置只提取 MC、Forge 和库。可选组件已打包时可略过构建命令。

```powershell
python -B tools/build.py --with client
$S = 'runtime/viewer-server'
$C = 'runtime/viewer-client'
$Java = 'C:/MTB-JDK8/bin/java.exe'
python -B tools/instance.py init $S --pack 'C:/packs/gtnh-server.zip' --profile forge --port 25742 --eula-accepted --allow-writes --jar dist/MineTestBridge-0.3.0.jar --jar dist/mtb_client-0.3.0.jar
python -B tests/client/pair.py pair --server $S --offline-test-user
python -B tests/client/pair.py prepare --game $C --cache 'C:/licensed-cache'
python -B tests/client/pair.py check --game $C
Copy-Item -LiteralPath dist/mtb_client-0.3.0.jar -Destination "$C/mods/"
python -B tools/instance.py serve $S --java $Java --writes
```

专服进入 `READY` 后另开终端启动同机客户端。每个终端重新定义路径变量。可追加 `--check-only` 校验配置而不启动游戏。默认只允许观察，`--allow-actions` 才允许定位、交互和第三方扩展，`--allow-capture` 单独授予世界及受控容器截图权限。专服与客户端需安装相同构建的可选插件。GTNH 测试应在新目录重做上述步骤，改用 `--profile gtnh`，并给客户端 `prepare` 追加 `--pack <官方 MultiMC ZIP>`，两端改用对应 Java。Qz 另见 [适配说明](Qz.md)。

```powershell
python -B tests/client/pair.py launch --server runtime/viewer-server --game runtime/viewer-client --java 'C:/MTB-JDK8/bin/java.exe' --allow-actions --allow-capture
```

客户端完成登录、区块显示后从控制终端提交。仅做逻辑测试可省略截图授权及下方 visual、capture、reject-gui 三行。实际游戏会打开图形窗口，脚本提供 noGrab 和独立鼠标辅助器，避免在测试时锁定或重新定位桌面指针。请勿同时操作该窗口，固定机位与背包应由单一场景控制。

```powershell
$env:PYTHONPATH = 'sdk-python'
$env:MTB_ROOT = (Resolve-Path runtime/viewer-server/mtb).Path
python -B -m mtb run scenarios/client/pose.json --fresh --wait 45
python -B -m mtb run scenarios/client/empty-hand.json --fresh --wait 45
python -B -m mtb run scenarios/client/chest.json --fresh --wait 120
python -B -m mtb run scenarios/client/renderer.json --fresh --wait 120
python -B -m mtb run scenarios/client/visual.json --fresh --wait 120
python -B -m mtb run scenarios/client/capture.json --fresh --wait 180
python -B -m mtb run scenarios/client/reject-gui.json --fresh --wait 30
python -B -m mtb run scenarios/client/reject-actor.json --fresh --wait 30
python -B tools/instance.py stop runtime/viewer-server
```

| 场景 | 独立预期与限制 |
| --- | --- |
| pose | 只读观察含位置、语言、当前窗口和 OpenGL 上下文。应为 OBSERVED。 |
| empty-hand | 在开箱或机器交互前运行。切换至空热键槽，若已空手则保持原槽。5 条断言核对专服确认、双端空手、手持数量和光标。 |
| chest | 在新世界空区 [296,96,296]，Alice 以服务端测试角色放箱并转入一块石头。新建且空手、无游标物品的 viewer 通过真实连接开箱，读取 63 个窗口槽，取出再放回。九条断言含双向服务端计数、窗口石头和最终账目。依赖空背包及原版 shift-click 顺序，整合包可能改写这两个前提。 |
| renderer | 预热 40 刻，采样 120 个渲染帧间隔。保留真实设备证据，结论 OBSERVED。 |
| visual | 新世界空区 [297,95,300] 放观察台，在固定角度取样一次，返回 PNG 相对路径、SHA-256 和字节数。无自动美观结论。 |
| capture | 在 chest 通过的同一工作副本执行。初始第一人称、FOV 70、HUD 可见。4 张世界图与 3 张容器图，20 条断言检查视角、窗口、物品转移和设置恢复。箱子位置、玩家脚下承托、背包和物品沿用 chest。 |
| reject-gui | 无窗口时请求 GUI 截图。期望 BLOCKED，错误码 CAPTURE_PRIVATE，任务禁止生成截图。命令行非零为预期。 |
| reject-actor | 使用服务端角色调用客户端动作，应返回 PERMISSION_DENIED。命令行非零为预期的拒绝路径。 |
| relogin | 在 chest 通过后正常停服、重启同一工作副本并重启客户端，再以 `--fresh` 提交此场景，重读原箱和界面。保留两个会话编号、登录日志与报告，才能证明真实跨进程重进。 |

`--fresh` 生成新 runId 并绑定当前会话。已有世界会保留箱子与观察台，复测新搭建需要新的世界副本。停止服务使用 `tools/instance.py stop`，配对成功后的客户端会在连接关闭时自动退出。安装前或停服后修改模组。卸载时从两端移除本 JAR 与依赖它的测试扩展，按需保留证据和独立测试世界。请勿把临时测试白名单或离线配置带到日常环境。

完成后可用 [evidence.py](../tests/client/evidence.py) 离线核验内置客户端场景。指定一个或多个完整任务目录，目录名应与实际 `taskId` 一致。核验器按随附的场景模板重新计算摘要、逐项比对断言与客户端、服务端回读，检查事件序列、PNG 摘要及分辨率，保留原始判定。核验重登时一起传入同一实例上次会话的 chest 任务，程序会检查时间先后和会话变化。实际进程退出、登录时间和 GPU 直通还需结合启动日志和主机记录。

```powershell
python -B tests/client/evidence.py "$env:MTB_ROOT/runs/paired01.chest" "$env:MTB_ROOT/runs/paired02.relogin"
python -B tests/client/evidence.py "$env:MTB_ROOT/runs/paired01.visual"
python -B tests/client/evidence.py "$env:MTB_ROOT/runs/paired03.capture" "$env:MTB_ROOT/runs/paired03.reject-gui"
```

### 核实双进程重启后重新登录

在已准备好配对与模组、尚未启动的隔离实例上，分两次运行启动器。两轮都使用原来的专服目录、客户端目录和模组。为两次启动选择不同的 runId，等待第一轮完成保存并退出再启动下一轮。这个 Forge 示例沿用上文的 `$S`、`$C` 和 `$Java`，第一轮要求目标位置空闲。GTNH 可在每轮把 `--case scenarios/client/empty-hand.json` 放到开箱场景前。

```powershell
python -B tools/lab.py --server $S --game $C --java $Java --run-id pre01 --writes --allow-actions --case scenarios/client/chest.json
if ($LASTEXITCODE -ne 0) { throw 'First run failed' }
python -B tools/lab.py --server $S --game $C --java $Java --run-id post01 --writes --allow-actions --case scenarios/client/relogin.json
if ($LASTEXITCODE -ne 0) { throw 'Restarted run failed' }
python -B tests/client/evidence.py --require-diagnostics --require-restart "$S/supervisor/lab-pre01/lab.json" "$S/supervisor/lab-post01/lab.json" "$S/mtb/runs/pre01.chest" "$S/mtb/runs/post01.relogin"
```

`--require-restart` 后依次传入两份最终 `lab.json`，再传入任务目录。可一同审计其他内置客户端场景，需恰好一份 chest 和一份 relogin。成功时 relogin 的审计结果增加 `restart.kind=server_and_client_restart`，列出两次启动、viewer 加入时间与握手尝试次数、退出时间、世界会话和 MTB 组件清单。

- 核对同一实例、世界、种子、维度、平台与包摘要，以及两轮不同的会话。启动器的 `clientLogin` 记录它在本次专服输出中读到对应角色加入游戏的时间。核验器要求先就绪和加入，再执行目标场景。任务摘要、断言数、耗时和判定须与启动器回执一致。
- 要求专服和客户端两轮均成功退出，无强制终止，前后进程运行时段不重叠。`clean` 由启动器根据专服保存与正常停服记录设置。另核对原箱窗口、第 0 槽的一块无标签原版石头和关窗回读。
- 对照 `artifacts`、`clientArtifacts`、专服加载的 MTB 版本与主 JAR 摘要。两轮使用相同的服务端清单和逐角色客户端清单，双端组件文件名与 SHA-256 匹配。清单不涵盖所有第三方模组。旧记录缺少必要字段时严格检查会拒绝，省略该开关仍可核对任务和会话。

此检查依赖本机生成的启动器记录和场景证据。它核验记录之间的一致性，无法排除整套记录被一同改写，或两轮之间存在其他操作。它只覆盖专服与客户端正常退出并重新启动，不证明同一专服进程运行期间的断网重连、原连接恢复或登录服务认证。

### 同一专服持续运行时断开并重进

使用单人白名单、离线合成身份 `viewer`、本机回环和单个隔离客户端目录。为本轮使用新建的空闲测试副本，不沿用已放好箱子的副本。启动器显式选择 `--reconnect` 时，专服 JVM 单独启用 `-Dmtb.client.allowDisconnect=true`。默认专服不注册 `fault.disconnect`。动作需要服务端写授权及客户端 `allowActions`。即使启用故障开关，也拒绝其他角色、多用户白名单、第二名在线玩家和非回环连接。

```powershell
python -B tools/lab.py --server $S --game $C --java $Java --run-id join01 --writes --allow-actions --reconnect
if ($LASTEXITCODE -ne 0) { throw 'Reconnect run failed' }
python -B tests/client/evidence.py --require-diagnostics --require-reconnect "$S/supervisor/lab-join01/lab.json" "$S/mtb/runs/join01.chest" "$S/mtb/runs/join01.disconnect" "$S/mtb/runs/join01.rejoin"
```

1. 首次连接完成 [chest](../scenarios/client/chest.json)，将一块石头放回 [296,96,296] 的原箱并关窗。`client.pose` 的 `server.connectionId` 是服务端按当前连接分配的随机 UUID。只有固定测试身份 `viewer` 会另附 `actor` 和测试 `uuid`。该标签只用于离线对照，不能作为动作参数。
2. [disconnect](../scenarios/client/disconnect.json) 先读取当前姿态，再执行 `{"id":"drop","op":"fault.disconnect"}`。它没有用户参数，不接受目标、消息或命令。只允许一个真实测试角色，断线后只可使用 `assert.equal`、`assert.range`、`assert.delta`、`assert.total`。两侧分别检查无容器、空光标、未使用物品或挥手、非潜行、未骑乘和未睡眠。客户端另检查无界面、视角属于本人、攻击与使用键均释放，只回报授权与空闲状态。
3. 专服在匹配授权后重新检查同一连接和权限，调用一次原版 `kickPlayerFromServer`，由原版处理通知、保存和退出。客户端确认与退出确认各有 100 专服刻的等待上限，任务本身仍受总预算约束。只有在后续刻读到原连接已关闭、玩家已从名单移除且人数为零才返回确认。对照 `results.drop.server.requestedTick` 与 `tick`。中途取消、掉线或超时时视为未确认，检查 `firstDifference` 和 `lastProgress` 中的 `pendingConfirmation`，先核实现场，禁止自动重发。
4. 启动器等待第一个客户端正常退出，再以同一身份和游戏目录启动新的客户端进程。[rejoin](../scenarios/client/rejoin.json) 通过原连接以外的新连接重读原箱第 0 槽的一块无标签石头，随后关窗。该场景不重新建箱、不重复转移。独立运行它只能验证当前身份与读数。

严格审计使用一份最终 `lab.json` 和三份任务目录。核对专服始终处于同一个 `worldSession`、原连接标识在断开前保持一致、新旧连接标识不同、两次加入的角色相同、首次客户端退出早于再次启动，且 MTB 组件清单一致。通过后才在 rejoin 报告增加 `reconnect.kind=same_server_new_client`。此结果覆盖原版主动断开和同服重新登录。它不覆盖物理断网、保留原客户端进程的重连、恢复原 TCP 连接或官方账号认证。专服也重启的对照使用上一节的 `--require-restart`。

### GTNH 初始物品与开窗排障

GTNH 或其他整合包可能在登录时发放指南书等物品。先读 `client.pose` 的 `client.hand` 和 `server.hand`，对照 `selected`（0 到 8）、`empty`、`count`、物品注册名 `item`（仅持物时）、`hasEmptySlot`、`cursorOccupied`、`sneaking`、`usingItem` 和 `containerOpen`。客户端另报告 `client.screenOpen`。不读取书页、物品显示名、提示文本或 NBT。

在确保已关闭界面且没有持物光标后，使用 [empty-hand.json](../scenarios/client/empty-hand.json) 或在第一个开窗步骤前插入 `{"id":"choose","op":"client.emptyHand"}`。操作要求服务端允许写入及客户端开启 `--allow-actions`。专服从原版九个热键槽中选择当前空槽或第一个空槽，客户端独立核对。实际切换调用原版 `PlayerControllerMP.updateController` 的手持栏同步路径，发送 `C09PacketHeldItemChange`。客户端下一刻重新读取，服务端确认选中槽和空手状态。若已空手会返回 `changed=false`、`method=already_empty`，无需切换。该动作不会移动、丢弃或创建物品，执行后保留空槽选择。

热键栏全满时返回 `NO_EMPTY_HOTBAR`，即便其他背包格为空也不会自动整理。打开任意界面、潜行、正在使用物品或光标持物时返回 `UNSAFE_WINDOW`。客户端与专服所见选中槽或待切换槽不一致，或切换过程中热键栏占用情况变化时返回 `HOTBAR_CHANGED`。此时先读取最新姿态与容器状态。NEI、任务书、教学弹窗或机器界面需要按适配器支持的操作正常关闭。切换空手不会替换整合包的开箱逻辑，也不会保证原版 shift-click 目标槽 62 可用。

## 机器外观与 GUI 取证

使用 [capture.json](../scenarios/client/capture.json) 可一次提交完整场景，按步骤 ID 取回需要的画面。先用 `client.view` 设置观察点和朝向。传送到新位置后给区块和机器留加载时间，可加 `wait.ticks` 或状态等待。以下是可嵌入场景的世界截图步骤。

```json
[
  {"id":"detail","op":"client.capture","thirdPerson":0,"fov":40},
  {"id":"wide","op":"client.capture","fov":110},
  {"id":"rear","op":"client.capture","thirdPerson":1,"fov":70},
  {"id":"front","op":"client.capture","thirdPerson":2,"fov":70}
]
```

| 参数 | 默认和限制 |
| --- | --- |
| gui | 默认为 false。世界帧须无界面。true 只允许当前已打开、由专服同步的容器。此时禁止传 thirdPerson、fov。 |
| thirdPerson | 省略时要求当前为第一人称。0 为第一人称，1 为背后，2 为正面。第三人称相机仍遵循游戏碰撞和遮挡规则。 |
| fov | 省略时沿用客户端设置。可指定 30 到 110 的整数。记录的是游戏设置值，药水或移动等效果可能影响实际投影。 |

正面视角会转向玩家。示例在背后、正面两次截图前分别调整偏航与俯仰，让目标落在人物侧边。实际机器可按占地修改观察点，保留足够净空。每个世界帧在渲染开始时保存并暂时设置视角、FOV 和隐藏 HUD。两帧结算后读取第三帧，在发布 PNG 之前恢复原设置并回读验证。取消、超时、断线和渲染异常也会触发清理。门控只确认连续帧的相机设置、画面尺寸与界面一致，未承诺地形或动画已经完成加载。

GUI 步骤使用 `{"id":"before","op":"client.capture","gui":true}`。容器应先由 `client.open` 或可信的机器适配器打开，随后配合 `client.gui` 读取槽位。专服确认在线玩家仅一人、窗口 ID 为正、容器可交互。客户端要求当前 `GuiContainer` 与玩家实际容器及专服窗口号一致，Forge 回调须确认本帧绘制了该界面。禁止聊天窗口、背包、主菜单、设置、玩家列表、调试叠层以及其他未受控界面。启用聊天显示时也拒绝 GUI 截图，专用启动器设置 `chatVisibility:2`。GUI 帧沿用原有 HUD、视角和 FOV。容器文字、物品标签、模组绘制的工具提示和叠层可能出现在帧内，仅在无私人内容的隔离账号和世界中使用。截图不读取桌面，不改变系统指针。

示例用 `before`、`taken`、`returned` 三张图记录取出前、取出后和放回后的同一箱子。每个状态都有结构化槽位读数，两个转移动作还有专服库存计数。最后关窗并通过 `client.pose` 检查原视角、FOV 和 HUD。截图任务失败时检查最后一个已确认窗口和真实库存，避免重复转移。机器测试可把箱子交互换为适配器允许的操作，用服务端 `gt.read`、`gt.timeline` 或库存断言检查业务结果。图片差异只用于核对画面，无法单独证明机器状态、材质或排版正确。

每帧记录 `results.<step>.client` 中的 `gui`、`thirdPerson`、`thirdPersonView`、`fov`、`hudHidden`、`windowId`、`before`、`settledFrames`、`restored`、尺寸、设备、时间和 `image` 摘要。GUI 另含简单类名 `screenClass`。窗口号可与对应 `server.windowId` 配对。图像位于 `runs/<taskId>/visual/<stepId>.png`。SDK 或 MCP 按任务及步骤读取已完成的指定画面，核验事件、PNG 结构、分辨率和 SHA-256。离线归档须保留 `runs/<taskId>/` 层级。

```python
from mtb import Bridge

shot = Bridge().image("paired03.capture", "taken")
print(shot.metadata)
```

## 同机双客户端

创建全新实例时指定 `--clients 2`，固定使用两个独立的本地测试身份。配对器按专服策略生成白名单，检查姓名、离线 UUID 及策略与握手的一致性。名单允许顺序变化，拒绝缺项、重复身份、错误 UUID 和其他用户。两个 Minecraft 进程各用独立的游戏目录、配置、临时目录与 JVM。专服校验两条仍在线的原生连接、白名单、身份与会话，每个连接独占回复队列。双端交互需同时启用主动操作权限。**有两人在线时，世界和 GUI 截图一律拒绝。**

在已接受 Minecraft EULA、具备合法服务端包与资源缓存且机器资源充足的前提下，可用以下示例创建 Forge 测试。GTNH 要求按前文分别准备两个含相同整合包的客户端，并为两端和专服选用相应 Java。Linux 使用本机图形会话，按需给 `lab.py` 指定渲染环境。

```powershell
$S = 'runtime/pair-server'
$A = 'runtime/pair-viewer'
$B = 'runtime/pair-viewer2'
$Java = 'C:/MTB-JDK8/bin/java.exe'
python -B tools/instance.py init $S --pack 'C:/packs/gtnh-server.zip' --profile forge --port 25743 --eula-accepted --allow-writes --clients 2 --jar dist/MineTestBridge-0.3.0.jar --jar dist/mtb_client-0.3.0.jar
python -B tests/client/pair.py pair --server $S --offline-test-user
foreach ($C in @($A,$B)) {
    python -B tests/client/pair.py prepare --game $C --cache 'C:/licensed-cache'
    python -B tests/client/pair.py check --game $C
    Copy-Item -LiteralPath dist/mtb_client-0.3.0.jar -Destination "$C/mods/"
}
python -B tools/lab.py --server $S --game $A --peer-game $B --java $Java --run-id two01 --writes --allow-actions --case scenarios/client/parallel.json --case 'scenarios/client/reject-multiview.json,BLOCKED,CAPTURE_PRIVATE' --case scenarios/client/parallel-chest.json --case scenarios/client/parallel-race.json
python -B tests/client/evidence.py --require-frame-sync "$S/mtb/runs/two01.parallel" "$S/mtb/runs/two01.reject-multiview" "$S/mtb/runs/two01.parallel-chest" "$S/mtb/runs/two01.parallel-race"
```

使用分进程启动时，先启动专服，再分别执行 `pair.py launch --actor viewer`、`pair.py launch --actor viewer2`，两次指定相同 `--server` 和不同 `--game`，其余参数同单端示例。只做帧采样可关闭动作授权。双端场景在顶层将主角色声明为 `viewer`，在 `actors` 声明 `viewer2`，二者的 kind 均为 `real_client`。新建单人实例无需更改已有命令。

| 场景 | 检查方法与边界 |
| --- | --- |
| [parallel](../scenarios/client/parallel.json) | 双端分别完成预热后，专服在同一刻下发正式采样，各采 120 个渲染帧间隔。三条断言核对两个样本数和采样时间重叠。帧时、设备型号、服务端刻耗时不设通过阈值。 |
| [reject-multiview](../scenarios/client/reject-multiview.json) | 先接收双端各 20 个帧间隔再请求截图。要求专服返回 CAPTURE_PRIVATE，任务不得生成视觉文件。 |
| [parallel-chest](../scenarios/client/parallel-chest.json) | 在新区域 [344,96,344] 放单箱，Alice 通过原生容器交互放入一块石头。两人分别从 Z 轴正负两侧开箱。核对双方窗口、同一方块实体和第 0 槽，再关窗并读取实际库存。8 条断言。 |
| [parallel-race](../scenarios/client/parallel-race.json) | 在新区域 [360,96,344] 重做上述准备。双方先读到同一块石头，再由专服同一刻下发两次 shift-click 指令，等待同步，核对唯一胜者、物品守恒、双端计数与关窗。12 条断言。物品保留在胜者背包。 |

真实双端会有各自的网络与渲染延迟。同一专服刻下发只限定调度时间。原版点击包到达和实际结算可能发生在不同刻。若第二个客户端执行时已经收到槽位变空的同步，仍只对空槽执行一次原版点击，记录 `sourceAlreadyEmpty=true`。这次观察只能证明先后点击的同步结果。要验证两端都尝试取出同一件物品，应确认两次 `sourceAlreadyEmpty` 均为 false。点击回执除 `before` 与下一刻的 `predictedCounts` 外，还通过原版接口记录 `slotCanTake`（`Slot.canTakeStack`）、`clickReturnedStack`（`PlayerControllerMP.windowClick` 是否返回非空栈）及点击当刻的 `immediateCounts`，用于对照点击当刻、下一客户端刻和最终同步结果。这些字段无法单独证明具体模组归因或服务端处理包的时间。异常结束时会取消未完成指令，尝试关闭仍匹配目标的空光标容器，保留已经产生的库存变化。复测前检查现场并选新区域或恢复干净快照。

双端结果的 `identities` 保存对应角色和 UUID，`stages.<阶段>.dispatchedTick` 与 `completedTick` 保存阶段起止，`stages.<阶段>.<角色>.client` 和 `server` 为双端各自回读。帧样本以同机系统时间 `startedMs`、`endedMs` 计算重叠时长，间隔本身用单调时钟。服务端从 `MinecraftServer.tickTimeArray` 读取请求至响应之间的已完成刻，`server.tickTimes` 含样本数、平均、P95 和最大耗时，单位为毫秒。双人同箱交互的 `server.before` 和 `after` 顺序为 [主玩家,第二玩家,箱子]，仅统计无 NBT 的原版石头。每个副本的玩家原始库存可能不同，按增量核验胜者。

### 双端帧采样与无重叠诊断

`client.parallel` 仅在同一台主机上比较系统毫秒时间。专服与两端安装同一版 `mtb_client`。双端帧采样全程只读，无需动作或截图授权。单端 `client.frames` 仍直接采样。用户脚本只指定 `peer` 和 `frames`，私有同步字段由专服生成。

1. 每端登录后须处于玩家视角，帧缓冲区尺寸有效，世界渲染开启，已退出地形下载界面，且玩家所在区块已进入客户端缓存。1.7.10 的 `ChunkProviderClient.chunkExists` 总返回真，因此还会排除占位 `EmptyChunk` 并检查 `isChunkLoaded`。每端先采 8 个连续的 `RenderTickEvent.END` 间隔并回执。预热窗口允许错开。
2. 专服收到两端有效回执后，在后续同一专服刻向两端各发送一次正式指令，最早采样时间 `releaseMs` 为下发时间加 500 毫秒。两端在达到该时间且渲染就绪的首个 END 建立各自基线，再各采脚本指定的 N 个连续间隔。迟到时照实记录。采样中失去渲染条件会中断。预热、等待和采样都消耗原任务预算，`server.tickTimes` 覆盖整个过程，`stages.frames` 仅包含正式采样。
3. 交集按 `min(endedMs) - max(startedMs)` 计算，必须严格大于零。两窗口相接或分离时返回 `BLOCKED / NO_FRAME_OVERLAP`，不会自动重采。客户端卡顿、系统时钟跳变或短窗口仍可导致失败。重叠只能说明同机观测窗口有交集，无法证明 GPU 同步提交或游戏刻一致。

在 `summary.json` 中，成功看 `results.sample.frameSync`，直接失败看 `firstDifference.frameSync`，任务超时或取消时看 `firstDifference.lastProgress.frameSync`（如已发布）。`ready` 和 `frames` 各记下发和完成刻、系统毫秒时间。每端仅在收到有效回执后由 `waiting` 变成 `complete`，此时可读 `frames`、`acceptedMs`、`startedMs`、`endedMs`、`clientTick`、`replyTick` 和 `replyMs`。等待中无法推断客户端已采几个间隔。尚未下发的阶段省略。正式样本另有 `frames.<角色>.startLagMs` 记录实际开始相对 `releaseMs` 的延迟。两端都完成后保留 `frames.signedOverlapMs`，例如 -240 表示窗口相隔 240 毫秒。

审计新版用 `--require-frame-sync`。未指定时仍能读取没有同步字段的旧版成功记录，残缺的新版记录会被拒绝。默认审计拒绝无重叠的任务。若要检查一次失败的 `parallel`，以下命令要求完整的两个窗口、对应事件和零次断言，输出保留原始 `BLOCKED`。旧版无重叠归档若未记录窗口，会报 `Frame windows unavailable` 并以非零状态退出。命令不会重新运行场景。

```powershell
python -B tests/client/evidence.py --require-frame-sync --allow-no-overlap "$S/mtb/runs/two01.parallel"
```

### 同箱争抢的只读时间线

使用同一版 `mtb_client` 安装在专服和两个客户端。以下命令使用上文准备的新实例，先测异常关窗，再测双方只读和争抢。三个箱子坐标都须留空。每轮使用新的 runId。执行负例前确认仍有空热键槽，也为胜者预留背包空槽。

```powershell
python -B tools/lab.py --server $S --game $A --peer-game $B --java $Java --run-id trace01 --writes --allow-actions --case 'scenarios/client/parallel-empty.json,BLOCKED,STACK_MISMATCH' --case scenarios/client/parallel-cleanup.json --case scenarios/client/parallel-chest.json --case scenarios/client/parallel-race.json
python -B tests/client/evidence.py --require-diagnostics --require-timeline "$S/mtb/runs/trace01.parallel-empty" "$S/mtb/runs/trace01.parallel-cleanup" "$S/mtb/runs/trace01.parallel-chest" "$S/mtb/runs/trace01.parallel-race"
```

- [parallel-empty](../scenarios/client/parallel-empty.json) 让 Alice 在 [376,96,344] 放原版空箱并保留石头。两名客户端都开箱后，专服进入 inspect 并拒绝向空箱发送争抢指令。期望 `BLOCKED / STACK_MISMATCH`，报告须给出实际计数和坐标。时间线应只有 open 的交换记录。
- [parallel-cleanup](../scenarios/client/parallel-cleanup.json) 随后只读采样 20 帧间隔，10 条断言核对客户端界面已关闭、双方客户端及专服回读的窗口号为 0、光标为空。离线联审要求同一实例、worldSession 和 runId，且已有更早的空箱拒绝或明确审查的同步失败。结果只说明复查时的状态，不能推断清理发生的准确时刻。

成功结果保存在 `results.dual.timeline`。开窗阶段开始后若操作出错，可在 `firstDifference.timeline` 查阅已取得的证据。外层预算耗尽或任务取消时检查 `firstDifference.lastProgress`，其中保留最近一次发布的专服状态、最近回执和双方最后一次共同核对通过的库存。若未进入开窗阶段、连接已断或动作提前中止，时间线可能缺失或仅有单侧回执。

| 字段 | 采样与解释 |
| --- | --- |
| `actors.<角色>.server` | 从 open 实际下发刻起，每次专服 END 回调推进动作之前采样。窗口号、光标占用、36 槽无标签石头总数和专服 `quantityOnly` 标志按角色分列。仅在匹配坐标的原版单箱中读取目标槽。 |
| `actors.<角色>.worldEnd` | 从 open 下发的下一刻起，目标世界在 `WorldTickEvent.END` 的被动样本。与同刻 `ServerTickEvent.END` 根据专服内部计数器配对。两端回执各用本地刻。 |
| `actors.<角色>.exchanges.<阶段>` | `sentTick` 是专服调用 MTB 发送接口的刻。`replyTick` 是专服主线程读到匹配 MTB 回执的刻。阶段依次为 open、inspect、可选 click 和 sync、close。 |
| `exchanges.<阶段>.client` | 客户端 END 回调接受指令及生成回执的 `acceptedTick`、`replyTick`。对应阶段另记调用原版接口的 `openCallTick`、`clickTick`、`closeCallTick`。点击时沿用实际调用前后的 `beforeClick` 和 `afterClick`，顺序为 [玩家,箱子]。 |
| `client.slotTrace` | [客户端原生槽变化](SlotTrace.md)，区分本机点击内外的变化。 |
| `client.observations` | 每个客户端在 END 回调动作后采样。相邻指令间的空闲刻并入下一份回执。仅记录当前活动 GuiChest 对应的单箱，箱子坐标由专服核对。`guiInits` 是自上一采样后 Forge GuiChest 界面初始化事件次数，调整窗口尺寸也可能触发。 |
| `slot0`、`cachedSlot0`、`canClick` | 第 0 槽实际石头数、原版 `Container.inventoryItemStacks` 同槽缓存，以及 `isPlayerNotUsingContainer` 在采样时的返回值。槽数 0 代表空，−1 代表其他栈或没有该缓存项。客户端缓存不一定跟随当前槽位。该标志不能替代 `Slot.canTakeStack`，缓存无法证明对端已收到更新。 |
| `checks`、`canInteract`、`eventResult` | Forge 1.7.10 的 `PlayerOpenContainerEvent` 在容器持续交互检查中触发。只统计两次专服采样间匹配目标的事件，记录最后一次原始可交互值和 LOWEST 监听时看到的事件结果。单刻可能多次检查。 |
| `lastAgreement` | 仅在 inspect 或 sync 阶段两名玩家的回执与专服权威计数全部一致后更新。包含阶段、专服刻、两个客户端刻和 [主玩家,第二玩家,箱子]。从未共同确认时为 null。 |

三个进程各有独立游戏刻。以相同的阶段和角色配对发送与回执，不能直接比较三条时间线的数字大小。`runs` 将连续相同状态合并到含首尾的 `first..last`，`worldFirst` 和 `worldLast` 是该段两端读到的本地世界总时间。每名玩家专服最多 32 段，每次客户端回执最多 16 段，超出时保留首尾各半。`samples` 含全部采样，`omittedTicks` 明示中间删去的刻数。`unavailable` 表示当刻无法获取状态。审计 JSON 中 `changes` 的刻号是首次观察到该状态的保留样本，事件数仅累计保留段。受限回执中没有 NBT 正文、聊天、原版包内容、系统输入或任意文件。

新报告用 `--require-slot-evidence` 检查两侧的槽监听和专服两个采样点。该选项拒绝不可用或截断的槽变化、世界 END 和专服 END 记录。若要分析证据缺失原因，可以去掉这个选项查看 `gaps` 和原判定。只有双人单箱的三个任务需要这项检查。

例如不同步时，在下列命令输出中对照 `paired.actual`、`paired.expected`、`paired.timeline.lastAgreement` 和两端 `exchanges.sync.client.changes`。命令只显式接受 `parallel-race` 在 sync 阶段等待满 200 个客户端刻后返回的 `BLOCKED / CLIENT_DESYNC`，保留原始判定。断线、超时或证据残缺继续报错。

```powershell
python -B tests/client/evidence.py --require-timeline --require-diagnostics --require-slot-evidence --allow-desync "$S/mtb/runs/trace01.parallel-race"
```

审核旧版归档时可以省略 `--require-timeline`。完全缺少时间线的旧记录可继续读取，已有时间线时始终检查其完整性。新报告若拒收异常客户端诊断，会在对应回执显示 `invalidTrace`，不改动原有库存判定。逐刻样本无法观测同一刻内已经消失的变化。这里没有拦截原版网络包、添加容器同步接收者、重发交易或强制刷新库存，因此无法确定原版点击包实际处理顺序，也无法单凭这些观察归因到具体模组。

## Linux x86_64 与直通核显

专服、客户端、控制器可在同一台已获授权的 Linux 主机分进程运行，使用同一非 root 测试账户、独立交换目录和本机回环。需要足够的 CPU、内存、私有显示会话和实际工作中的 OpenGL。Forge 两端 JVM 最大堆分别为 1536 MiB 和 2 GiB，GTNH 示例分别为 5900 MiB 和 5 GiB，仍需预留堆外与系统内存。共用测试机时按主机既有调度与负载约定串行跑重任务。本工具不登录云主机、创建远程服务、开放 X11 TCP、修改显卡权限或安装驱动。

1. 由主机操作者提供独立的本地 Xorg 图形会话并为运行用户授予必要的渲染设备访问权限。检查该会话下的 GPU 设备、驱动与 `glxinfo -B`。DISPLAY 必须是本地形式如 `:97`。若显示会话依赖 XAUTHORITY，让专用显示会话提供相应环境变量，程序会把 HOME 指向隔离目录。不要共享别人的桌面或授权文件。
2. 准备已有合法许可的缓存。若缓存仅含 Windows 原生库，`--fetch-linux-natives` 可显式选择下载缺少的 JInput 和 LWJGL 公开原生库。下载仅访问指定 HTTPS 上游且按 SHA-256 校验，其他游戏文件仍要求本地提供。默认全离线。两个操作系统分别生成独立副本。
3. 同机选择测试端口，按前文 `tools/instance.py init`、`pair`、`serve` 顺序创建全新专服。直接传 Linux 绝对路径。客户端按下面的命令运行。最后一个命令在专服 READY 后执行。

```sh
umask 077
export PYTHONPATH=sdk-python
export MTB_ROOT="$PWD/runtime/viewer-server/mtb"
python3 -B tests/client/pair.py prepare --platform linux --game runtime/viewer-linux --cache /srv/mtb-cache --fetch-linux-natives
python3 -B tests/client/pair.py check --game runtime/viewer-linux
cp dist/mtb_client-0.3.0.jar runtime/viewer-linux/mods/
python3 -B tests/client/pair.py display --require-gpu
python3 -B tests/client/pair.py launch --game runtime/viewer-linux --server runtime/viewer-server --java /opt/jdk8/bin/java --allow-actions --allow-capture --require-gpu
```

`display --require-gpu` 在现有本机显示会话中运行 `glxinfo -B`，要求 direct rendering 和 Accelerated 均为 yes，同时拒绝 llvmpipe 等已知软件渲染。部分驱动没有 Accelerated 字段，此时结果为 unverified，可先执行不带该参数的 `display` 保留诊断。Java 游戏中再运行 `renderer.json`，核对 `results.device.client.gl` 与 `results.timing.client.start.gl`、`end.gl` 中的 `GL_VENDOR`、`GL_RENDERER` 和 `GL_VERSION`，以及起止分辨率、视距、垂直同步和帧率上限。与预期核显型号及主机侧设备对照后再标为 GPU 结果。单凭设备节点可见、主机具有直通核显、GLX 服务能启动或字符串分类 `hardware_candidate` 都不足以证明游戏在用它。

无硬件图形环境但已有 Xvfb 和 Mesa 时，可选软件回退。以下示例只在专用账户创建局部虚拟显示，并禁用 TCP 监听。结果应单列为软件渲染，勿与核显帧时混合。

```sh
xvfb-run -a -s "-screen 0 1280x800x24 -nolisten tcp +extension GLX" python3 -B tests/client/pair.py launch --game runtime/viewer-linux --server runtime/viewer-server --java /opt/jdk8/bin/java --allow-actions --software
```

## 单箱的两端槽位对照

后续开发版的 [chest-slots](../scenarios/client/chest-slots.json) 使用一个已配对且允许交互的真实测试客户端。原有 chest 场景不变。在全新场地按上文登录后执行以下命令，无需截图权限。

```powershell
python -B -m mtb run scenarios/client/chest-slots.json --fresh --wait 90
```

服务器角色先在 [312,96,296] 放入一块石头。真实客户端通过 `client.open` 打开箱子，`client.gui` 读取箱内 27 槽，再经原版 Shift 点击取出，读取 9 格快捷栏，放回、关窗并核对最终物品数。预期共 13 条断言。不要在同一场地盲目复跑。

- `client.slots` 数组下标从当前页的 0 开始。每项的 `slot` 是完整窗口槽号，`local` 是所属库存的槽号，`player` 标记玩家库存，`x,y` 是槽位相对于容器界面左上角的坐标。快捷栏起于窗口槽 54，该页第 8 项（从 0 计）对应窗口槽 62、快捷栏第 8 格（从 0 计）。非空时只读注册名、数量、元数据和是否有 NBT，不读取槽内物品的标签正文、显示名或提示。
- `server.slotCheck` 仅关联本次任务中专服已核实的单箱。专服检查容器实例、窗口号、方块实体和可交互性。客户端要求当前 GuiChest 与实际打开的原版容器相同且光标无物品。两端都按原始请求的分页范围读取。专服不接受客户端另报的槽号来寻址。
- `MATCH` 表示当页字段一致，`checked` 为检查槽数。`DIFFERENCE` 给出 `differentSlots` 和第一个差异的 `firstDifference.slot/field/server`。用 `slot - offset` 在 `client.slots` 中查客户端原始项。`xyz` 给出所核对箱子的世界坐标。没有可确认的单箱、窗口已换、分页无效或为空时返回 `UNAVAILABLE` 和原因。其他容器的旧有观察字段继续可用。
- 双端采样可能相隔多个游戏刻。差异本身无法证明丢包或复制物品。一致也仅涵盖本页公开字段，不能证明标签内容、画面或未读槽位一致。只有带独立预期的断言才计入验收。

## 消息与 API

客户端从 `-Dmtb.client.enabled=true`、`root`、`session`、`actor` 和 `port` 同前缀参数取得本机配对信息。`allowActions` 和 `allowCapture` 分别控制主动操作和截图，`detachedInput` 配合 `-Dfml.noGrab=true` 禁止原版抓取或重定位指针。`exitOnDisconnect` 在成功配对后断服时退出。预装器负责设置这些值。每条消息最大 24 KiB，网络线程仅复制字节，场景与 GUI 在两侧正确的游戏线程处理。

| 动作 | 参数和结果 |
| --- | --- |
| client.pose | 无参数。返回脚部与眼部坐标、偏航俯仰、视场角、分辨率、视距、GL 信息、双端手持状态、客户端是否打开界面和测试连接标识。 |
| fault.disconnect | 无参数。仅显式启用的单人隔离专服可用，断开本人后等待确认。仅返回客户端授权和专服断开回读，重启客户端由启动器负责。 |
| client.emptyHand | 无参数。通过真实客户端选择空热键槽，返回 previousSlot、client.changed、client.method、双端 hand 和 server.confirmed。 |
| client.gui | 可选 offset、limit，默认 0 和 32，最多 64 槽。读取 GuiContainer 的窗口号、原版箱子或背包标题、Forge InitGuiEvent 可见的按钮列表上限 24、槽位坐标与物品键。未知窗口明确报告缺失。非容器界面不读取聊天、表单或任意输入。ModularUI 自绘文本和自绘按钮需要独立适配。 |
| client.view | 夹具动作。at 为脚部整数 XYZ，yaw 为 −360..360，pitch 为 −90..90。需实心承托和两格净空。客户端先同意定位，专服调用 setPlayerLocation，再等待客户端同步回读。这是机位准备，未覆盖玩家行走。 |
| client.open | at 指向单个原版箱子，空手、非潜行、无遮挡、距离不大于 4.5、无已有窗口。按客户端准星实际命中，检查 Forge 事件并使用 PlayerControllerMP.onPlayerRightClick。专服验证真实窗口及方块实体。 |
| client.transfer | at、slot（窗口槽号 0..62）、item、count、可选 meta。只接纳完整无 NBT 栈，目标至少有一空槽。通过 PlayerControllerMP.windowClick 发出 shift-click，客户端记录 `slotCanTake`、`clickReturnedStack`、`before`、当刻 `immediateCounts` 与下一刻 `predictedCounts`，与服务端 `before`、`counts` 分列，顺序均为 [玩家,箱子]。 |
| client.close | at 指向当前箱子，调用客户端 closeScreen 并确认服务端恢复玩家容器。 |
| client.frames | frames 为 1..1800。采样 RenderTickEvent.END 之间的间隔，含帧率限制。给出中位数、最近秩 P95、最大帧间隔、平均 FPS、总耗时与采样 JVM 已用堆峰值。 |
| client.parallel | peer 为另一个已声明的网络角色，frames 为 1..1800。确认双端重叠采样并记录专服刻耗时。 |
| client.parallelChest | peer 与 at 必填，race 默认 false。需要单箱第 0 槽仅一块无标签石头，X、Y 与箱子相同且 Z 偏移 ±2 的位置有实心承托和两格净空。两人选择空手并定位，随后进行真实开箱、可选争抢、库存复核和关窗。 |
| client.capture | 可选 gui、thirdPerson、fov，详见上方取证说明。默认单人在线、第一人称、无 GUI、临时隐藏 HUD。仅读取游戏内 OpenGL 帧缓冲，最多 8,388,608 像素，后台导出 PNG，禁止指定文件名和覆盖旧图。本地文件系统须支持硬链接。 |

每个结果中的 `client` 是真实客户端观察，`server` 是专服侧记录。用户脚本不能指定任意网络参数、磁盘路径或类名。适配器可在物理客户端初始化时通过 `mtb.client.api.ClientExtensions.register` 注册可信、按刻推进的 `ClientAction`。服务端按任务持有 `mtb.client.server.ClientRelay`，通过 `exchange(ctx, step)` 发送受限数据，等待时返回 null，终止时调用 `close()`。自定义动作必须独立执行区域、材料、权限、事件与世界回读检查。

## 本组件的验证边界

`python -B tests/client/check.py` 在无游戏进程下检查消息编解码、边界拒绝、扩展注册、帧时统计、渲染器分类、模拟帧缓冲翻转、不可覆盖导出、基础目录与启动预检。先构建客户端 JAR 才能检查成品字节码与 Forge 事件可见性。初次启动暴露了 FML 跨包事件包装器无法访问 `ScreenReader` 的 `IllegalAccessError`，已把该类改为 public 并对源码和发行 JAR 添加回归检查。

本地 Windows 上的 `paired01` 使用 Forge 1.7.10、带 Qz 的隔离专服和独立游戏客户端。测试身份为本地白名单 `viewer`。原始证据保存在专服的 `mtb/runs/paired01.<场景>/`，不会随发行包分发。

| 场景 | 实机结果 |
| --- | --- |
| pose | OBSERVED。渲染器为 Intel(R) Arc(TM) B390 GPU，OpenGL 4.6.0，驱动 32.0.101.9150。 |
| chest | PASS，9 条断言通过。窗口为 GuiChest，63 槽。第 5364 刻服务端实测 [玩家,箱子] 从 [0,1] 变为 [1,0]，客户端在窗口槽 62 读到背包槽 8 的石头。第 5371 刻服务端确认归还后为 [0,1]。 |
| reject-actor | BLOCKED。服务端测试角色尝试请求真实客户端观察，返回 PERMISSION_DENIED。 |
| visual | OBSERVED。分辨率 1024 × 640，视距 4，帧率上限 60，关闭垂直同步。120 个间隔的中位数为 16.83125 ms，P95 为 18.5749 ms，最大值为 29.827 ms。复核 PNG 可见箱子与石台，无 HUD 和桌面。 |
| paired02.relogin | PASS，5 条断言通过。两份专服日志、两份客户端日志和两次运行的环境记录显示，同一实例保存区块、双端退出、双端重启，viewer 在新会话重新登录。重新打开 [296,96,296] 原箱，在窗口第 0 槽仍读到一块石头，随后服务端确认关窗。 |

该图共 14,494 字节，SHA-256 为 `2b652da6e7b356b5ae68e3070d126e6188fe20a4b23c8d47d941a98cf0f35a19`。帧时包含限帧与同机负载，只记录这次运行。该轮未验证官方登录、跨机连接或云端核显。

首次 `paired01.chest` 的 setup 事件把 Alice 的角色类型误记为主角色类型，离线核验会报告 `actorKind mismatch for setup`。保留原始报告。该步骤结果中的 `kind=server_actor`、`networked=false` 和场景角色声明一致。真实客户端仅参与观察、机位、开箱、转移和关窗。

在 Windows 上已使用真实依赖分别准备并校验 Forge 与 GTNH 的 Windows、Linux 配置。四种配置的离线命令行检查使用合成握手，不计入实机验收。云端渲染、多人实机及 GTNH 的验收请按主项目的独立运行记录核对。

审计候选版本时使用 `python -B tests/client/evidence.py --require-diagnostics <各任务目录>`。单端取出与归还、双端争抢都必须提供三个新字段。未带该开关时兼容完全缺少诊断组的旧归档，拒绝残缺组。`bothSawStackAtClick=false` 表示一方点到了已清空的槽，只能验证先后点击。详见 [双端历史证据](tests/ct112-2026-12-21.md)。
