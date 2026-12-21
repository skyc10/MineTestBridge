# Forge 1.7.10 测试角色与库存

这些场景在隔离专服运行。先按根目录说明安装，确认 `MTB_ROOT` 指向该实例的 `mtb/`，执行 `python -m mtb status`。确认返回的 `worldSession`、`actors`、`writable`、`bounds` 与 `writes`。样例使用可写的 `alice` 与 `bob`、只读的 `observer`，方块和物品至少允许 `minecraft:stone` 与 `minecraft:chest`。工具场景另需 `minecraft:iron_pickaxe`，交换场景另需 `minecraft:iron_ingot`。

## 一次提交

从安装目录执行。直接从源码运行时可设置 `$env:PYTHONPATH='sdk-python'`。

```powershell
python -m mtb validate scenarios/actors/box-reload.json
python -m mtb run scenarios/actors/box-reload.json --fresh --wait 90
```

`--fresh` 绑定当前会话并分配新的运行编号。重试同一请求时，使用不变的场景和编号。再次用 `--fresh` 会启动另一轮实验，需要空白世界副本或另一处坐标。下面的例子在另一处空地执行两角色争抢，并用完全相同的请求验证入队去重。

```python
import json
import uuid
from pathlib import Path
from mtb import Bridge

bridge = Bridge()
scene = json.loads(Path("scenarios/actors/race.json").read_text(encoding="utf-8"))
scene.update(worldSession=bridge.status()["worldSession"], runId="race-" + uuid.uuid4().hex)
ticket = bridge.run(scene)
again = bridge.run(scene)
assert again["duplicate"] and again["taskId"] == ticket["taskId"]
summary = bridge.wait(ticket["taskId"], timeout=90)
if summary["verdict"] != "PASS":
    raise RuntimeError(summary.get("firstDifference"))
print(summary["results"]["contestA"]["attempts"])
```

每个场景只在当前任务内持有角色实体。跨进程复核箱内物品时，先正常保存停服，再启动同一隔离世界的工作副本，使用新的会话运行 `box-readback.json`。不要重发上一次的写动作。

## 证据边界

| 角色 | 实际执行 | 未覆盖 |
| --- | --- | --- |
| `server_actor` | 独立 `EntityPlayerMP`、生存模式、独立 UUID、背包和本地服务端容器处理器 | 登录、网络延迟、玩家列表、自然移动、客户端收包和渲染 |
| `fake_player` | Forge `FakePlayer`，同样通过原生物品与容器入口 | Forge 会屏蔽部分方法，另有模组明确拒绝模拟玩家 |
| `real_client` | 此角色模块不接管真实账号，未接入相应客户端执行器时明确拒绝 | 不能从前两种角色推断真实联机表现 |

角色配置在服务端，脚本只声明已允许的 `id` 与 `kind`。同一类型和逻辑 ID 使用稳定的合成 UUID，游戏名称带 `MTB_` 前缀。创建时与后续操作前检查在线冲突和管理员身份。名称或 UUID 已由在线玩家占用、合成身份具有 OP 权限时拒绝操作。写入需要任务主角色和实际操作者均有权限，转移时按 `from` 或 `to` 的角色核对。只读角色不能放置、转移物品、切换连接或加入测试队。连接处理器不建立套接字、不开新端口、不登录在线账号。

### 生命周期

| `lifecycle` | `connected` | `inventoryAvailable` | 可以验证的状态 |
| --- | --- | --- | --- |
| `declared` | false | false | 任务声明、稳定身份和服务端记分板。没有实体，背包未知 |
| `active` | true | true | 本任务的服务端实体及其真实库存。没有网络连接 |
| `disconnected` | false | false | 任务保存内存副本，暂无可操作实体 |

`player.state` 不会触发原版实体的出生点查询或统计加载。读取尚未创建的背包得到 `ACTOR_NOT_CREATED`。先执行有写权限的 `player.teleport`，或使用 `fixture.box` 完成定位与供料。未定位时不可点击、挖掘、行走或转移物品。任务结束即释放角色，跨次实验只复用身份。

断开前必须关闭容器并清空光标。重连前检查原脚部、头部是否在授权范围和已加载区块中，再检查实体碰撞箱，并复核背包序列化结果。若位置被占用，报告 `COLLISION` 和原位置，失败证据中仍为 `disconnected`，不强制清除阻挡或对外提供半恢复的背包。

## 动作速查

完整字段见 [角色动作表](../protocol/actors.json)。省略 `actor` 时使用主角色。数组和槽位从 0 开始。

| 动作 | 参数和效果 | 可断言结果 |
| --- | --- | --- |
| `fixture.box` | `at,item,count`，可选 `actor,meta,byPlayer`。要求背包和箱位为空。绑定 `步骤ID.box`，准备角色站位和物品 | `xyz,placedBy,consumed,block,meta,supplied,before,after` |
| `fixture.attachBox` | 只绑定 `at` 已加载的原版单箱。需要时先 `world.load` | `xyz,box,slots` |
| `fixture.give` | 只向空背包槽准备一组白名单物品，可指定 `slot`、`meta` | `slot,supplied` |
| `fixture.team` | `team` 是任务内队伍标签，绑定受控角色到原版记分板 | `team,registered,size,owned` |
| `player.state` | 独立身份与当前状态 | `uuid,lifecycle,connected,networked,allowed,scoreboard,inventoryAvailable`，有实体时含 `slots`，定位后含 `xyz,yaw,pitch` |
| `player.teleport`、`player.move` | `at` 是脚部格。前者可加载区块，后者通过 `moveEntity` 水平平移至相邻格，检查阻挡 | `xyz,method` |
| `player.look`、`player.sneak`、`player.select` | 设置整数角度 `yaw,pitch`、`enabled` 或快捷栏 `slot` 0..8 | `yaw,pitch,sneaking,selected` |
| `player.interact` | 对 `at` 执行原生右键，使用当前手持物。指定 `face` 时必须实际命中该面 | `handled,face,events,block,meta`，打开容器时含服务端槽位快照 |
| `player.break` | 对 `at` 发起左键并按真实 tick 推进挖掘，服从工具、硬度和取消事件 | `blockBefore,blockAfter,ticks,events` |
| `fault.denyInteraction` | 仅对紧接的同角色、同 `at` 的 `player.interact` 注入一次 Forge 事件取消 | `armed,targetStep`，下一动作检查 `injected,events.0.cancelled,handled` |
| `player.transfer` | `from,to` 之一是角色，另一端是前置箱引用。指定 `item,count`，可选 `meta,fromSlot,toSlot` | `accepted,verifiedAfterClose,receipts,beforeCounts,afterCounts,before,after`，数量顺序为来源、目标 |
| `player.swap` | 交换 `box` 引用的单箱 `slot` 0..26 和角色 `hotbar` 0..8 中的整栈。可指定 `actor` | `accepted,verifiedAfterClose,receipts,clicks,before,after`。物品与数量取自真实槽位 |
| `player.race` | `from` 引用仅剩一个指定 `item` 的箱，`contenders` 指定两名不同角色。已授权者须预先在可达处 | `successes,counts,attempts,tick,preparedActors`。数量顺序为第一角色、第二角色、箱 |
| `inventory.read`、`inventory.inspect` | 按 `targets,item,meta` 读取数量，或按 `target` 查看非空槽。读箱时重新查找当前方块实体 | `counts,total,inventories` 或 `size,slots` |
| `player.disconnect`、`player.reconnect` | 任务内断开模拟角色，重新创建同身份实体，从内存 NBT 恢复背包及位置、朝向、潜行和选中槽，并核对背包 | `connected,slots,scoreboard` |

### 原版放置与交互

`fixture.box` 默认走夹具路径，直接准备空箱。设置 `byPlayer:true` 时，框架在目标下方和向南两格的站位下方各放一块石头，给角色一只箱子。角色对支撑的上表面执行 `ItemInWorldManager.activateBlockOrUseItem`。服务端检查实际扣料、方块类型、方块实体和空库存，再放入用于转移的背包物品。支撑与供料均记作夹具。角色自身放箱在 `interaction` 中单列。脚本需要预留箱位上方、四侧和站位头部，不能与相邻箱合并。

交互会向目标自动转头。按服务端可达距离与方块射线判定视线，指定面为 0 下、1 上、2 北、3 南、4 西、5 东。若射线先撞到另一格，`firstDifference.xyz` 保留请求的目标格，`firstDifference.obstruction.xyz` 和 `face` 标出首个命中格与面。普通 Forge 事件取消时报告 `EVENT_CANCELLED`。模组单独拒绝用物品或用方块时，MTB 也会停止本次点击，报告 `USE_DENIED` 并记录原始 `useItem` 与 `useBlock`。交互后读取到的容器属于服务端，最多返回 256 个槽位，随后关闭。文本布局、按钮和真实用户看到的结果需要独立客户端证据。

角色交互限定为本次点击的世界、角色、目标格、面和左右键。挖掘逐 tick 复核目标的方块、元数据与方块实体，不允许顺带熄灭邻格火焰。单方块及多方块放置会核对 Forge 事件快照中的世界、维度、区块、坐标、替换前后方块权限和受保护的方块实体，拒绝时要求 Forge 取消放置。检查只覆盖进入相应原生入口和事件的动作，不能隔离模组自行发起的任意副作用。测试实例仍需使用独立副本。

角色不会被加入世界在线玩家列表，测试没有玩家重力、寻路、饥饿和连续按键时序。挖掘仍使用角色的实际工具与 `onGround` 状态，悬空时会受到原版速度惩罚，不宜据此推断真人耗时。放置或挖掘可以触发相邻更新及模组事件，写入白名单只应包含已核对的测试项。资源补充、传送、原版队伍配置属于环境准备。

### 库存守恒与竞争

读取单箱直接查询已加载区块的方块和方块实体索引，不调用会补建丢失方块实体的 `World.getTileEntity`。每次读取都检查箱位、上盖和侧面邻格，跨区块时需预先加载涉及的区块。箱子卸载后返回 `CHUNK_UNLOADED`，原处没有有效原版单箱时返回 `MISSING_BOX` 或 `DOUBLE_CHEST`。

`inventory.read` 按 `targets` 的顺序给出 `inventories`。涉及一个箱子时，顶层 `xyz` 指向该箱。涉及多个箱子时，顶层省略 `xyz`，请按下标查看各自的 `inventories[i].xyz`。仅有角色时沿用第一位角色的定位，未定位则省略。

转移操作经空手打开真实单箱、检查 `ContainerChest.canInteractWith` 和槽位权限、在服务端调用 `NetHandlerPlayServer.processClickWindow`，记录每次原生 S32 交易确认。每个 `receipts` 元素包含窗口、事务编号、容器槽、鼠标键与确认值。关闭容器后再次核对箱子身份、来源减量、目标增量和空光标。两个库存的所有槽都与操作前的独立副本比较，包括栈数量、损伤值和 NBT。全部一致才会出现 `verifiedAfterClose=true`。审计只检查差异，不回写预期值。

请求的数量须来自单个栈，也需单个目标槽容纳。部分转移通过右键逐个放下，再把剩余物交还原槽。背包可操作槽为 0..35，单箱槽为 0..26。计数按注册名与物品损伤值，默认 `meta=0`。不同 NBT 的栈不混合，报告以 `tagged` 标记 NBT 的存在，不把它当作完整业务身份。

两名有权限的角色争抢时先分别读到相同的最后一件物品。服务器在同一 tick 按 `contenders` 顺序处理两次取物。失效的第二次点击应收到 `accepted=false`，对应 `STALE_SLOT`。整个过程只使用游戏线程。

只读角色可以作为争抢负例。此时有写权限的主角色通过 `player.race` 显式准备参赛库存，`preparedActors` 列出本步新建的只读角色实体，确保零物品来自真实读取。只读角色在开箱前被拦截并记录 `PERMISSION_DENIED`，不会产生交易确认。结束时同样复查其库存没有变化。

`fixture.team` 只管理本任务创建的原版记分板队伍。它拒绝采用重名队伍或迁移已有外部成员。正常结束、取消、超时清理时只移出本次加入的角色，并移除仍是同一对象的空队伍。意外进程终止可能留下队伍，建议在新的隔离副本重试。原版记分板和 GTNHLib 团队各有独立身份，后者由 GT 适配器或业务会话验证。

### 箱格与快捷栏交换

先通过 `fixture.box` 或 `fixture.attachBox` 绑定单箱。以下步骤使用先前的 `setup.box`，要求 `alice` 已经定位在能看到和够到单箱的位置。

```json
{"id":"exchange","op":"player.swap","actor":"alice","box":"setup.box","slot":26,"hotbar":8}
```

服务器审核主角色和操作者的权限，核对箱子与两个非空栈的注册名白名单。操作前需要空光标、已关闭的窗口及至少一个空快捷栏槽。临时切换至空手，通过真实右键与 Forge 事件打开单箱，再恢复原选中槽。仅适用于实际映射为 27 个单箱槽和 36 个玩家槽的原版窗口。双箱、自定义布局、超出容量或不可取放的槽位均会阻塞交换。

在 1.7.10 中，对已有物品的箱格直接按一个有物品的快捷键，原版会尝试把旧快捷栏栈并入背包。为了保留每个其他槽位的内容，MTB 只对一侧为空的槽位执行原版数字键点击。只有一个目标槽有物品时按一次。两个目标槽都有物品时执行以下三次点击。

1. 在箱格按临时空快捷键，把箱中物品取至临时槽。
2. 在已空的箱格按目标快捷键，把目标快捷栏整栈放入箱格。
3. 在临时槽按目标快捷键，把临时槽整栈放入目标快捷栏。

每次通过服务端 `NetHandlerPlayServer.processClickWindow` 提交 C0E，`mode=2`，`button` 为 0..8，`slot` 为窗口槽号。箱格 0..26 对应窗口 0..26，快捷栏 0..8 对应窗口 54..62。此模式的原版返回值为 null，单凭 S32 确认无法证明库存有变化。即使物品类型相同，仍可交换不同数量、损伤值或 NBT 的整栈。两侧均空或物品、数量、损伤值及 NBT 全部相同时返回 `NO_CHANGE`，不会打开容器。

| 证据 | 含义 |
| --- | --- |
| `before`、`after` | 两个目标槽 `box`、`hotbar`，临时槽号 `spareHotbar` 及内容 `spare`，选中槽 `selected`、光标 `cursor`、两个库存的件数合计 `total`。两边都有物品时 `sameNbt` 记录标签是否相等 |
| `receipts` | 每次服务端 S32 的窗口号、事务编号、确认值，以及对应的点击槽号、模式和键位 |
| `clicks` | 每次尝试的窗口槽号和键位，实际结果在 `after`，通过逐槽审计后有 `verified=true` |
| `accepted`、`verifiedAfterClose` | 全部点击确认且逐次审计完成后为 `accepted=true`。关闭窗口后复核原箱身份、空光标、原选中槽、总量及双方每个槽的物品、数量、损伤值和 NBT 后才有 `verifiedAfterClose=true` |

三个点击发生在同一个服务端 tick，其他模组仍可能在中途改变状态。失败时停止后续点击，保留实际结果，不自动回滚或重试。查看 `firstDifference.xyz`、`firstDifference.evidence.transaction` 中的已确认步骤和 `evidence.before/after` 中的完整槽位摘要。需要重新实验时使用新的空白副本。

## 可执行场景

以下为 [场景目录](../scenarios/actors/) 的预期，实际结论以各次报告为准。箱位除另注外统一 `y=80,z=520`，测试地应留空，世界预留 x=519..649 和 759..777、y=79..81、z=519..522。远离出生点，避免原版保留出生区块影响卸载。

| 文件 | 位置与前提 | 预期 |
| --- | --- | --- |
| `box-reload.json` | x=520 | 原生放箱、两次确认、卸载与重载后数量均为 [0,1] |
| `box-readback.json` | x=520，同一世界新进程 | 只绑定原箱，保留一件物品 |
| `race.json` | x=536 | 两轮交换请求顺序，各一名获胜者与一次过时点击拒绝 |
| `race-denied.json` | x=552 | 只读角色被拒，合法角色取得唯一物品 |
| `partial-reconnect.json` | x=568 | 5 件中存 2，模拟重连后按槽取回 1，最终 [4,1] |
| `fake-box.json` | x=584 | FakePlayer 放箱和转移，单独记录模组拒绝 |
| `insufficient.json` | x=600 | 故意申请 2 件，只有 1 件，预期阻塞于 `INSUFFICIENT_ITEMS` |
| `obstructed.json` | x=616 | 注入遮挡，预期阻塞于 `NO_LINE_OF_SIGHT` |
| `tool-use.json` | x=632 | 选择快捷栏、原生放石、逐刻用铁镐挖掘、世界与耐久复查。纯 Forge 下铁镐损伤值从 0 增至 1 |
| `deny-interaction.json` | x=648 | 在 Forge 事件中取消一次放置，复查背包与世界不变，再次操作必须成功 |
| [swap.json](../scenarios/actors/swap.json) | x=760 | 30 条断言。相同物品不同数量、不同物品、单边空槽取出与存入，四次交换应分别有 3、3、1、1 条 S32 |
| [swap-no-change.json](../scenarios/actors/swap-no-change.json) | x=776 | 两侧各一块石头，预期阻塞于 `NO_CHANGE`，应无交换回执，前后库存不变 |
| `teams.json`、`teams-after.json` | 顺序运行 | 两队、换队、模拟重连，下一任务验证成员已退出 |

`insufficient`、`obstructed` 和 `swap-no-change` 属于预期阻塞样例。除了核对错误码和坐标，还要比较 `firstDifference.evidence` 的前后库存。错误码符合预期不能改写该次场景自身的 `BLOCKED`。

## 保护性测试

在源码根目录的 `.local/deps/` 准备 [锁定的编译依赖](../tools/deps.lock.json) 后，以下命令使用真实 1.7.10 库存、NBT 和 C0E/S32 数据包类，验证访问控制、库存差异、编解码与场景契约。该检查不启动 Minecraft。

```powershell
$out = '.local/actors/tests'
New-Item -ItemType Directory -Force $out | Out-Null
javac --release 8 -encoding UTF-8 -proc:none -sourcepath 'platform/forge1710/src/main/java;core/src/main/java' -classpath '.local/deps/*' -d $out tests/actors/ActorChecks.java
if ($LASTEXITCODE -ne 0) { throw 'Actor checks did not compile' }
Push-Location -LiteralPath .local/actors
try { java -cp 'tests;../deps/*' mtb.forge.ActorChecks ../.. } finally { Pop-Location }
if ($LASTEXITCODE -ne 0) { throw 'Actor checks failed' }
$env:PYTHONPATH = 'sdk-python'
python -B tests/actors/live_guards.py
python -B tests/actors/check_swap.py
```

[交换离线检查](../tests/actors/check_swap.py) 在临时 JVM 中使用锁定的原版 `ContainerChest.slotClick`、`InventoryPlayer` 和 C0E。为了构造玩家，测试环境使用无区块、无存档的内存世界及仅接受空合成格的配方夹具，夹具只存在于测试进程的类路径。此检查覆盖 27×9 个槽位组合、单边空槽、数量与 NBT 差异、第三方槽位保护和中断后的实际状态。它不产生服务端 S32，不能替代隔离专服上的两份交换场景。

[实机负例脚本](../tests/actors/live_guards.py) 默认只验证场景。由集成者在全新隔离平坦世界、空白区域 `x=664..745,y=80..81,z=519..526` 执行以下命令。脚本会留下箱子和石头，需要新的空白副本才能重做实验。

```powershell
python -B tests/actors/live_guards.py --submit $env:MTB_ROOT
```

脚本检查未创建背包、原地重连被阻挡、箱子邻格越过区块预算、越距点击、相邻双箱、卸载后尝试绑定和移动碰撞。七份报告都应是 `BLOCKED`。检查器逐一比对错误步骤、错误码、坐标和相关角色状态，并校验 `repro.json` 只保留至首次失败步骤。
