# 原生建造与逐格核验

`blueprint.build` 用来准备原生测试夹具，在主世界的隔离空地直接设置白名单内的普通方块。它不消耗玩家背包，不经过 Qz 施工，不验证客户端投影、领地权限或 GT 机器成型。测试 Qz 时只复用本页的捕获、扫描与断言，施工由 Qz 宿主完成。

## 先试公开小样

使用 Python 3.11+。从仓库根或保留相同目录结构的解压包运行。先按安装说明启动新的回环测试服，设置 `MTB_ROOT` 指向这个实例的 `mtb/` 目录。源码运行时可以在当前 PowerShell 窗口临时指定 SDK 路径。

```powershell
$env:PYTHONPATH = (Resolve-Path sdk-python).Path
python -B -m mtb status
python -B -m mtb validate scenarios/blueprint/small.json
python -B -m mtb run scenarios/blueprint/small.json --fresh --wait 90
python -B -m mtb run scenarios/blueprint/wrong-state.json --fresh --wait 90
python -B -m mtb run scenarios/blueprint/shortage.json --fresh --wait 90
```

| 场景 | 前提与预期 |
| --- | --- |
| [small](../scenarios/blueprint/small.json) | 在 736,80,736 起的空地放一颗保留标记。镜像后旋转，实放 5 格、显式空气 1 格。核实 12 个位置与预期相符，切换净空要求后找到唯一障碍 736,80,737，移除标记再核实零差异。 |
| [wrong-state](../scenarios/blueprint/wrong-state.json) | 在 752,80,752 起放两块相同玻璃，改变第二块颜色。需精确返回 `wrong=1`、坐标 753,80,752 和错误的 metadata。修复后复查。 |
| [shortage](../scenarios/blueprint/shortage.json) | 设定夹具材料额度 1，实际需 2。期望 `BLOCKED / MATERIAL_SHORTAGE`、坐标 769,80,768，CLI 非零退出。拒绝发生在该动作加载和放置之前。 |

`--fresh` 会创建新运行标识并绑定当前会话。已搭好的区域会拒绝重复写入。重跑时换新空地或恢复隔离副本。不要用新请求重试中途崩溃的施工，先按报告检查实际世界。

## 19 张交接样本

原卡、模型、对照表与实测证据保存在本机私有目录。默认从 `private/MTB-v1/fixtures` 读取，其他位置用 `--fixtures` 传给矩阵脚本。编译器校验摘要清单、原卡字节、模型连续段、材料映射、CSV 和几何统计，然后把独立模型编译到场景。原生路径不解码 PNG。脚本无须安装 Qz。

```powershell
python -B adapters/blueprint/mtb_blueprint.py private/MTB-v1/fixtures ALL
python -B adapters/blueprint/run_matrix.py --all
```

上述两条只做离线检查。矩阵的离线结论为 `NOT_RUN`。准备新的隔离平坦世界，在下列命令前确认试验场足够大，避免其他夹具占用。坐标固定，子集与全套会使用相同位置。

```powershell
python -B adapters/blueprint/run_matrix.py --run-id native01 --cards T01 T02 --execute
python -B adapters/blueprint/run_matrix.py --run-id native01 --all --execute
```

第一条先检查温室与捕蝇草外观。第二条继续同一会话的矩阵时，前两项命中相同请求，只执行剩余样本。脚本一次提交一张完整场景，按序等待，遇到失败停止，保留其余项为 `NOT_RUN`。可指定 `--out` 写到新的私有 JSON 文件，旧报告不会被覆盖。默认首个位置为 960,24,960，五列，每列每排间隔 160 格。可用 `--at X Y Z` 修改首个位置。T01 旋转 90°，T03 和 T04 分别镜像 X 与 Z，最大样本 A09 最后执行。全套合计 370,102 个模型实体，包含联合台与单卡的重复样本。

正常保存、停服并重启同一工作副本以后，保持坐标、卡片与数据版本不变，使用下列命令复核存盘状态。

```powershell
python -B adapters/blueprint/run_matrix.py --run-id native01 --all --verify --execute
```

复核会显式加载区块，读取世界并断言，不会再次放块。若只建过 T01 和 T02，把 `--all` 改为 `--cards T01 T02`。再次重启复核要换新的运行标识。每个任务的原始证据在 `MTB_ROOT/runs/<taskId>/`，私有场景含完整模型，不能随工具公开。

## 离线核查原生矩阵与冷恢复

[audit_matrix.py](../adapters/blueprint/audit_matrix.py) 读取已结束的两个隔离实例、冷快照和候选主 JAR。它不依赖在线握手，不会启动游戏、发送任务或重写世界。下面的路径表示一组归档。使用 `tools/instance.py snapshot` 保存第一实例后，在新实例中以 `--restore` 恢复并执行矩阵的 `--verify`。原地重启读回可作功能观察，缺少独立的冷恢复链。

```powershell
python -B adapters/blueprint/audit_matrix.py --build-root runtime/one/mtb --run-id native01 --verify-root runtime/two/mtb --verify-run-id restored --snapshot runtime/cold --jar dist/MineTestBridge-1.0.0.jar --out private/native-audit.json
```

默认核查全部 19 张。加 `--cards T02` 可只核查一张，仍使用全量矩阵的固定槽位。`--verify-run-id` 省略时沿用 `--run-id`。若建造时改变了原点、角色或样本位置，应同时传入对应的 `--at X Y Z`、`--actor` 或 `--fixtures`。如保留了两次 `run_matrix.py --out` 的汇总文件，可加 `--build-report private/build.json --verify-report private/verify.json`，逐项比对选中的卡。独立归档可以位于不同磁盘。`--out` 只创建输入目录以外的新文件，省略则输出 JSON 到标准输出。

| 字段 | 判断范围 |
| --- | --- |
| `build.cards`、`verify.cards` | `reported` 保留服务端原始判定，`check` 给出离线核查结果。缺少任务或终态摘要时为 `NOT_RUN`。已宣告完成但证据缺失、矛盾或任务失败时为 `FAIL`，查看 `issue`、`firstDifference`。预期检出的故障另记入 `expectedFault`。 |
| `contentVerdict` | 固定 v1 清单，按原卡、模型、槽位和变换重建请求，校验原始字节摘要。交叉检查实际环境、步骤和断言、事件顺序、材料、扫描格数、差异与首末探针。T01 缺块、T02 障碍必须在预期坐标检出且最终清理。复查脚本只加载和观察，不能再放块。 |
| `coldRestore` | 要求不同会话、不同隔离实例及一致世界种子。核对建造与停服时间、正常保存、全部快照文件摘要、涉及的区域文件、源实例和恢复策略。新档应有 `binding=environment_and_policy`。仅恢复策略能关联旧档时标为 `legacy_policy_only`。 |
| `artifact` | 比对两轮主 JAR、源码和整合包摘要、模组及适配器环境，再核对指定候选 JAR 的实际摘要与内嵌构建信息。`changes` 列出变更字段。即使版本号、Git 提交号相同，JAR 变化、工作树清洁状态未知或旧档来源不完整也会阻止同成品验收。 |

顶层 `verdict=PASS` 且 `allCards=true` 才覆盖整套矩阵、冷恢复与指定成品。单卡成功只覆盖所选卡。未传 `--jar` 或 `--snapshot` 时对应核查无法完成。退出码 0 表示所选范围全部通过，1 表示报告中有失败、阻塞或未执行，2 表示输入或输出错误。

此工具核查已有服务端逐格扫描的计数、明细、事件和快照来源。它不解析区域文件里的每一格，也无法证明整份归档未经协同改写。历史数据依然是对应版本的观察，当前交付验收应使用实际候选 JAR 重新运行两轮。

## 生成单份场景

```powershell
$session = (python -B -m mtb status | ConvertFrom-Json).worldSession
python -B adapters/blueprint/mtb_blueprint.py private/MTB-v1/fixtures T02 --scene obstruct --session $session --at 304 64 304 --anchor 2 0 4 --rotation 90 --out private/T02-west.json
python -B -m mtb run private/T02-west.json --wait 90
```

也可以用 Python 生成脚本交给 MCP 的 `mtb_run`。传入的是场景对象，游戏端不接收模型路径或 Python 源码。

```python
import sys
sys.path.insert(0, "adapters/blueprint")
import mtb_blueprint as bp
from mtb import Bridge

bridge = Bridge()
plan = bp.fixture("private/MTB-v1/fixtures", "T01")
request = bp.scene(plan, [384, 64, 384], bridge.status()["worldSession"],
                   run_id="greenhouse", request_id="rotation90", rotation=90, mode="repair")
receipt = bridge.run(request, strict_capabilities=True)
summary = bridge.wait(receipt["taskId"], timeout=90)
print(summary["verdict"], summary["firstDifference"])
```

| 生成模式 | 行为 |
| --- | --- |
| `native` | 在空场建造，等待两个游戏刻，逐格读取全体积，要求所有保留格为空。 |
| `verify` | 原地加载与逐格核验，适合跨进程复核已清理标记的样本。 |
| `preserve` | 放置一颗保留标记，捕获场地，施工后对比保留格，再单独移除标记并复查。 |
| `repair` | 在 `preserve` 基础上故意拆一块，要求独立扫描返回且仅返回这一个缺块及其坐标，修复后复扫。 |
| `obstruct` | 证明原卡保留障碍，切换至净空要求后必须定位唯一障碍。单独的清理步骤移除人工标记并再次扫描。 |
| `missing` | 故意拆一块并要求零差异，预期 `FAIL / ASSERTION_FAILED`，保留缺块现场。 |
| `shortage` | 把原生夹具材料额度设为零，预期拒绝施工。没有实际玩家扣料。 |

生成器还从输入独立计算体积、整体材料数量、首末实体的世界位置与状态，使用 `world.get` 再次读取两点。这样可以发现 Java 建造器与扫描器共用变换造成的系统性偏差。

准备联合台的功能副本时，使用 `bp.omit_box(plan, [5,1,20], [5,5,5])` 或在 T00 编译时传 `--omit 5 1 20 5 5 5`。派生图保留完整 125 格空间，只摆放其余 6,770 个实体。保留完整原图与原卡，派生计划不冒用原卡 SHA-256。正式机器接入由外部业务插件处理。

## BioTech B3 与 B5 联调输入

使用 [biotech_inputs.py](../adapters/blueprint/biotech_inputs.py) 可以一次导出四向角色表、T00 的功能留空副本及可执行场景。工具按 v1 摘要锁定私有输入，核对 T00 的 12 个部件及各单卡中共 11,204 个位置，再将 T02 原模型与 `roles.csv` 的四向共 500 项坐标逐项比对。只需要 Python 与 SDK。导出不连接游戏，输出目录必须是新目录。

```powershell
python -B adapters/blueprint/biotech_inputs.py --fixtures private/MTB-v1/fixtures --controller 800 72 800 --facing west --out private/b5-west
```

`--controller` 指定 K 的世界 XYZ。T02 中 K 的局部坐标为 (2,0,4)，T00 中 T02 的偏移为 (5,1,20)，所以在整台上以 (7,1,24) 作为局部锚点。`--facing` 可选 south、west、north、east，分别对应 0°、90°、180°、270°。上例西向台的最小角为 (788,71,793)，入口为 (788,71,830)，需要空出的区域从 (800,72,798) 到 (804,76,802)，两端均包含。

| 导出文件 | 使用方式 |
| --- | --- |
| `manifest.json` | 私有输入摘要、派生文件摘要、所选朝向、目标 K、入口与包围盒。导出时 `execution=NOT_RUN`。 |
| `roles.json`、`roles.csv` | 每方向 125 个角色。包含符号、角色名、要求为空与否、T02 及 T00 局部坐标、相对 K 的偏移与世界坐标。业务插件可取 `views.west.cells` 等对应方向的数据。 |
| `B3-<方向>-preflight.json` | 在独立测试区检查该方向的整块 5³ 体积。显式加载后用蓝图空气约束和 `world.clearance` 分别读取，要求无方块、无方块实体且无未加载格。 |
| `B5-plan.json` | 联合台的派生计划。剔除 53 个占位实体，所有 125 格都标为显式空气。保留 6,770 个其他实体和 74,875 个省略位。 |
| `B5-build.json` | 先做所选方向的 B3 净空预检，成功后再原生建造，按完整 81,770 格核对现场，再复查整个机器空间。碰到障碍直接报告相应坐标，不清除障碍。 |
| `B5-verify.json` | 重启后复核已搭好的留空台。需要在安装业务机器之前执行。 |

以下示例用新隔离空场，在任何实际机器安装之前检查四向。应先把 `MTB_ROOT` 设成该实例的队列目录。选择 `--fresh` 可以绑定当前会话并分配新运行号。如果使用 `--session` 和 `--run-id` 导出并依赖请求去重，提交时去掉 `--fresh`。

```powershell
$env:PYTHONPATH = (Resolve-Path sdk-python).Path
foreach ($face in 'south','west','north','east') {
    python -B -m mtb run "private/b5-west/B3-$face-preflight.json" --fresh --wait 90
    if ($LASTEXITCODE -ne 0) { throw "B3 preflight failed for $face" }
}
python -B -m mtb run private/b5-west/B5-build.json --fresh --wait 240
```

正常保存停服，重新启动同一隔离世界后执行下列命令。

```powershell
python -B -m mtb run private/b5-west/B5-verify.json --fresh --wait 240
```

四向数据围绕同一个 K 生成，空间会重叠。要同时搭四台真机，应为每台另选独立空场并重新导出。业务插件使用所选方向的 53 个实体角色与 72 个强制空气位做安装和验收，具体方块、仓口、朝向、所有权和订单预期由对应业务版本确定。脚本没有代放真实机器或执行订单。接入后不再使用要求整腔为空的 `B5-verify`，应按机器版场景检查。

## 通用计划与坐标

一步必须给出 `at`，并在 `plan` 与 `source` 中任选一个。前者是内联的紧凑计划，后者是本任务前序蓝图步骤的标识。复用计划时默认继承旋转、镜像和局部锚点，仍需显式提供世界位置。不同任务之间不能复用内存中的引用。

```json
{
  "id": "build", "op": "blueprint.build", "at": [64,80,64],
  "rotation": 90, "mirror": "none", "anchor": [1,0,0],
  "plan": {
    "size": [3,1,2],
    "palette": [{"block":"minecraft:stone","meta":0},{"block":"minecraft:air","meta":0}],
    "runs": [[0,0,0,3,0],[0,1,1,1,1]]
  }
}
```

- 尺寸与坐标均按 XYZ。局部原点为西北底角，东、上、南分别为正 X、Y、Z。先按局部 `x` 或 `z` 镜像，默认 `none`，再绕 Y 旋转 0、90、180 或 270 度。90 度时 `(dx,dy,dz) → (-dz,dy,dx)`。无锚点时 `at` 为变换后包围盒最小角，有锚点时 `at` 为该局部格的目标世界坐标。
- 每段使用 `[y,z,x,n,paletteIndex]`，向正 X 连续 n 格。必须按 Y、Z、X 排序，长度为正，不能重叠、越界或横跨两行。调色板索引从 0 开始，使用稳定注册名和 0–15 的 metadata。可选 `sourceSha256` 为输入卡摘要，由操作者侧编译器校验，游戏侧不会重新读取本地 PNG。
- 省略位置代表保留现场。显式 `minecraft:air@0` 要求现场为空，原生建造拒绝清除障碍。净空模式另行要求所有省略位置为空。普通方块需实际为空且没有方块实体和碰撞实体才可放置。可选 `supply` 为与调色板等长的非负整数列表，只用于夹具额度检查。
- 支持本批 19 张样本的全部材料变换，另处理原版石英柱、木材等轴向和部分朝向 metadata。未知变换返回 `UNSUPPORTED`，不要推断其他模组方块的朝向。原生建造不能放置含方块实体的方块。
- 调色板最多 256 项，连续段最多 131,072 段。场景不超过 8 MiB，单个体积及总位置预算上限均为 4,194,304，区块上限 256。建造按显式位置计费，捕获和核验按整个体积计费，另计普通操作。A09 的原生建造、全场扫描及两个独立读取点共需 3,680,926 格。额外捕获或重复复扫应拆到新任务。

## 独立扫描与 Qz 联用

| 动作 | 作用与默认值 |
| --- | --- |
| `blueprint.capture` | 逐格记录当前方块、metadata 与是否存在方块实体。默认 `load=false`，未加载会阻止捕获。状态仅在本次任务中保留。 |
| `blueprint.build` | 默认 `load=true`。完整预检后分批处理，写入前复查占用，写入后读回该位置。结束时仍需独立核验。 |
| `blueprint.verify` | 默认 `load=false`，未加载单独计数。没有基线时跳过保留格比较，`baseline` 指向同一来源和变换的捕获步骤，可对比保留格。设置 `clearance=true` 会把保留格当作硬性空气。设置 `unchanged=true` 需提供基线，比较整个体积且不能同时启用净空要求。 |

Qz 投影前先捕获场地为 `before`，投影后对同一范围运行 `blueprint.verify`，设置 `source="before"`、`baseline="before"`、`unchanged=true`。断言 `total=0` 后才继续正式施工。施工结束后再次核验，移除 `unchanged`，比较模型及原有保留格。投影可见性和真实扣料需要独立的客户端与宿主证据。

扫描结果中的 `total` 是所有差异数量。分类包括 `missing`、`wrong`、`extra`、`preservedChanged`、`changed`、`unloaded`。`matched` 为实际比较并匹配的格数，`ignoredPreserve` 为未要求比较的保留格数。`firstDifference` 附世界 `xyz`、变换前 `local`、`expected`、`actual` 与 `kind`。返回全部差异区块的分类计数及各自首个差异，详细坐标最多 64 条。需要继续定位可在未变化的现场以 `offset=nextOffset` 重新扫描，这会重新计费。不同时间的扫描不是同一快照。

`world-diff.json` 按扫描步骤保留整条时间线，顶层 `total` 累加各次扫描的差异。故障已按预期检出且最终修复时，任务可以通过，同时保留注入期间的非零差异。查最终状态请看最后一次扫描，如 `scans.clean.total`。

每个动作的 `timing` 给出耗时与切片工作时间的中位数、P95、最大值，以及采样到的 JVM 已用堆峰值。单次切片目标 3 毫秒，最多处理 8,192 个扫描格或放置 512 块。区块生成及单次游戏调用可能超过目标。切片工作时间不能替代整个服务器 tick、帧时或进程峰值内存。保留格比较覆盖方块身份、metadata 和方块实体存在性。内部 NBT、背包和机器状态需额外观察。多刻扫描期间世界可能继续变化，报告中的 `firstTick` 与 `lastTick` 给出观测窗口。

## 同层通行与高度变化

`world.reachable` 读取服务端实际方块，在四邻格中查找站立路径。`at`、`end` 与 `path` 均为脚所在格的世界 XYZ，支撑面在下一格。默认 `maxStep=0`、`maxDrop=0` 保留同层 `level_grid`。不同高度目标需显式开启上升或下降，否则报告 `UNSUPPORTED`。

```json
{"id":"walk","op":"world.reachable","at":[917,80,920],"end":[922,80,920],"maxStep":1,"maxDrop":3,"maxNodes":512}
```

| 参数 | 允许值与作用 |
| --- | --- |
| `maxStep` | 0 或 1。允许上升一格时，检查起跳上方、脚位及目标头顶净空。 |
| `maxDrop` | 0 到 3。逐格检查落下经过的空间，遇到的第一块完整支撑决定落点。 |
| `maxNodes` | 1 到 8,192，默认 1,024。含起点。位于同一 XZ、不同高度的两个站立位置分别计数。 |

开启高度变化后模型记为 `step_grid`。搜索以水平移动次数为代价，找到路径后按顺序复查。成功返回 `reachable=true`、含两端的 `path`、步数 `length`、累计上升和下降格数 `ascent`、`descent`。没有可行路径时，`firstBlocked` 是首个被拒绝的位置，`firstDifference` 与 `xyz` 优先给出向目标靠近时首次发现的障碍，包含碰撞、净空或支撑类别、实际方块和原因。这个坐标帮助排查，移除单点后仍需复查。

动作只读已加载区块，须提前通过 `world.load` 或建造、核验步骤申请所需区块。每次实际读取计入格数预算，触及不同区块也计费。每次调用最多处理 128 个工作单元，切片目标 2 毫秒，单个调用可能超时。进度含已发现节点 `visited`、已展开节点 `expanded` 与实际读取数量 `reads`。输出中的 `firstTick` 和 `lastTick` 限定观测窗口。跨刻重复读取同一位置发现状态变化时返回 `TERRAIN_CHANGED`。多刻观测不能保证同一瞬间全图静止。

只分类白名单内的原版整块、空气和少数无碰撞植物、火把等。单层半砖、栅栏、液体、方块实体和未知模组形状会产生 `UNSUPPORTED_TERRAIN`。遇到未加载、越界或未分类的侧路时，可以返回经过复核的其他路线，同时给出 `unknownBranches` 和 `firstUnknown`，此时未知区域可能存在更短路线。若搜索结论依赖未知区域，返回具体错误码及坐标。节点额度或任务预算不足会返回 `SEARCH_LIMIT` 或 `BUDGET_EXCEEDED`。这些情况都不会据此判为不可达。

路径是静态几何观察，不能证明实体实际行走、跳跃、坠落无伤，或联网玩家能通过门禁。动作不会移动玩家，也不处理斜向攀爬、梯子、流体、实体碰撞及动态机械。

### 公开验收场景

在新的隔离空场运行。最后两份为预期非零退出的负例，分别检查报告中的错误码。

```powershell
python -B -m mtb run scenarios/world/walk-and-power.json --fresh --wait 120
python -B -m mtb run scenarios/blueprint/walk-heights.json --fresh --wait 120
python -B -m mtb run scenarios/blueprint/walk-limit.json --fresh --wait 120
python -B -m mtb run scenarios/blueprint/walk-unloaded.json --fresh --wait 120
```

- `walk-and-power` 回归原有同层通行、阻挡、恢复及红石观测。
- `walk-heights` 放置六块石头，检查同层、连续上升及三格落差，把下降限制改为两格后要求在 (922,80,920) 发现支撑不足。再在 (918,82,920) 加入玻璃低顶棚，要求报告 `RISE_CLEARANCE`，拆除后验证回程。
- `walk-limit` 建造三格直道，仅允许一个节点，应为 `BLOCKED / SEARCH_LIMIT`。
- `walk-unloaded` 先断言 (1960,80,-1960) 区块未加载，再只读探路，应为 `BLOCKED / CHUNK_UNLOADED`。若前提断言失败，需另选确实未加载的区域。

### 私有 T00 入口至上桥

[walk_t00.py](../scenarios/blueprint/walk_t00.py) 用摘要锁定的模型生成完整原生建造与复查场景。默认原点 (1800,64,1800)，可通过 `--origin X Y Z` 修改。确认建筑范围及外圈一格为空，输出路径需为新文件。

```powershell
python -B scenarios/blueprint/walk_t00.py --out private/T00-walk.json
python -B scenarios/blueprint/walk_t00.py --verify-only --out private/T00-walk-reload.json
python -B -m mtb run private/T00-walk.json --fresh --wait 240
```

正常保存并重启同一隔离世界，再运行复查。

```powershell
python -B -m mtb run private/T00-walk-reload.json --fresh --wait 240
```

两份场景均先逐格核验 81,770 格，再观察入口 (1837,65,1836) 至上桥 (1832,68,1827) 的往返。每程期望 14 步，去程累计上升 3 格，回程累计下降 3 格。第二份只加载和核验，保留原建筑。离线测试另用 Python 独立遍历模型，与 Java 搜索结果和交接布局的 1,862 个可落脚位置交叉核对。实机结论只覆盖报告中读取的现场与往返步行路径。

## 可选吞吐模式

只在没有客户端的隔离专服显式使用 `--blueprint-throughput`。默认 3 ms、8,192 次访问、512 次放置。在连续五个有效负载样本均低于 25 ms 时放宽到 12 ms、32,768 次访问，放置上限仍为 512。样本达到 35 ms、有玩家在线、计时缺失或不连续时立即退回。不会加速游戏时间、跳过预检、减少验格或增加操作预算。单次区块加载仍可能超时。

Forge 1.7.10 在 ServerTickEvent.END 前写入计时数组。这里取当前原版计时与上一刻原版计时加上一片 MTB 实际用时的较大值。其他模组的刻末工作未计入。`timing.priorServerTicks` 保留原版读数，`sliceLoad` 单列该估计值。逐阶段的 `phases` 含 `visits/segments/workUs`。`widerSlices`、`reductions` 和 `limitedByTime/Writes/Visits` 用于解释调度，同一片可触及多个限制。[对照步骤](tests/1.0.0-修订复测.md)要求同一包与冷恢复复核。

## 离线复查

```powershell
python -B -m unittest discover -s tests/blueprint -v
```

可通过 `MTB_FIXTURES` 指定 v1 样本目录，`MTB_GSON` 指定 Gson 2.2.4 JAR。JDK 17+ 编译 Java 8 API 范围内的纯核心测试。缺少样本或工具时对应测试显示跳过。具备全部输入时，用四个方向和三种镜像设置分别核对 Python 与 Java 的逐格坐标及材料索引摘要，并用独立角色表检查 500 个 T02 朝向坐标。实机验收以各任务的服务端报告为准。
