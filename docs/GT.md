# GTNH 2.9.3 可选适配器

`mtb_gt` 0.5.0 用于 Forge 1.7.10 专服。它从 GT5U 公开接口读取机器、配方和逐刻状态。无需修改 GT、被测模组或 MTB 核心。未安装适配器、未加载 `gregtech` 或 GT 版本不等于 `5.09.54.279` 时，不注册 GT 动作。通过 `mtb_status` 检查 `adapters.gt` 和各项 `capabilities`。

[真实 LV 供电与加工](GtPower.md) 使用专服原速。默认无权安装或补充物料。`gt.powerSetup`、`gt.powerConnect` 和 `gt.powerFeed` 需要显式启用夹具。

## 安装和运行

1. 按主文档创建新的本机回环隔离服，使用官方 GTNH 2.9.3 完整服务端。将 MTB 专服 JAR 和可选 `mtb_gt` JAR 放入该副本的 `mods/`，不要部署到日常服务器。客户端无需此插件。
2. 默认注册 `gt.discover`、`gt.read`、`gt.ports`、`gt.timeline`、`gt.powerRead` 和 `gt.waitFull`。准备测试夹具还需要在该隔离服 JVM 启动参数中添加 `-Dmtb.gt.fixture=true`，启用 MTB 写入并授权 `alice/server_actor`。不要将整个 `gregtech:gt.blockmachines` 放入通用建造白名单。
3. 示例使用 `[96,100,96]..[111,130,111]` 内的空地。每组选择新的测试世界和唯一运行编号。下一组不要复用上次的机器位置。
4. 正常停服后移除可选 JAR 和 JVM 参数即可卸载。插件无自有方块或世界数据，测试世界中的 GT 机器仍需 GT。测试结束后归档该工作副本。

例如，在源码根目录准备 `.local/gtnh.zip` 和两个 JAR。只有操作者已接受 [Minecraft EULA](https://aka.ms/MinecraftEULA) 时才使用以下初始化命令。第一终端保持运行，示例的 `java` 需指向适合完整 GTNH 2.9.3 Java 17–26 发行包的 JVM。

```powershell
python -B tools/instance.py init runtime/gt01 --profile gtnh --pack .local/gtnh.zip --port 25743 --eula-accepted --allow-writes --jar dist/MineTestBridge-0.5.0.jar --jar dist/mtb_gt-0.5.0.jar
python -B tools/instance.py serve runtime/gt01 --java java --writes --gt-fixtures
```

等待启动成功后，在第二终端运行以下命令。`MTB_ROOT` 指向该服的 `mtb/` 交换目录。脚本也接受 `--root`。发现阶段不会写游戏对象。夹具阶段只适用于已启用写测试的副本。

```powershell
$env:MTB_ROOT = (Resolve-Path runtime/gt01/mtb).Path
python -B tests/gt/live.py --run-id gt01 --phase discover
python -B tests/gt/live.py --run-id gt01 --phase fixtures
python -B tests/gt/live.py --run-id gt01 --phase ports
python -B tools/instance.py stop runtime/gt01
```

确认上次退出记录中 `clean=true` 后，在第一终端执行 `python -B tools/instance.py serve runtime/gt01 --java java --writes`。重载时保留区块加载权限，可以关闭新建 GT 夹具的开关。确认会话改变后，在第二终端执行下列命令。若新副本使用新的交换目录，给 `reload` 额外传入 `--before-root <重启前交换目录>`，并将当前 `MTB_ROOT` 指向新实例。跨副本重载须另外核对停服快照摘要与来源，脚本只比较会话和已观测设备。再次读取端口时换新编号，避免与旧会话的请求冲突。

```powershell
python -B tests/gt/live.py --run-id gt01 --phase reload
python -B tests/gt/live.py --run-id gt02 --phase ports
python -B tools/instance.py stop runtime/gt01
```

可通过 `mtb_run` 直接提交 [scenarios/gt](../scenarios/gt/) 的 JSON。先将 `worldSession` 替换为本次握手值，保持同一请求的身份与内容不变。证据位于交换目录下的 `runs/<runId>.<requestId>/`。重发会返回已有记录。

## 动作

所有动作均在服务端游戏线程执行。动作结构由 [gt.json](../protocol/gt.json) 定义。不可读时返回具体错误或 `unavailable`，断言缺失字段不能给出通过结论。

| 动作 | 参数和结果 |
| --- | --- |
| `gt.discover` | `kind` 取 `machines`、`maps`、`recipes`。可指定 `namespace`、`offset` 和 `limit`。默认从 0 开始，8 条，最多 16 条。结果含 `items`、`scanned`、`hasMore`，有下一页时使用 `nextOffset`。 |
| `gt.read` | 必填 `at`。按需指定 `side`，可取六向或默认 `UNKNOWN`。库存分页用 `offset` 和 `limit`，每次最多 64 个槽。返回 `xyz`、`tick`、注册名 `block`、原始 `meta`、机器逻辑名 `name`、诊断用 `metaTileId`、`facing`、`energy`、`progress`、`inventory`、`fluids` 和 `unavailable`。 |
| `gt.ports` | 只接受 `at`。一次在同一服务端 tick 读取一个已加载机器的等级、端口、覆盖板和六面槽罐视图。仅计一个位置，不读邻居。详见下节。 |
| `gt.timeline` | 必填 `at`、`ticks`，1 至 200 次采样。每个服务端 tick 只采集一次，记录各 `samples[].tick`、`energy` 和 `progress`。遇到替换、失效或未加载时停止。检查 `missedTicks`，不补造缺失样本。 |
| `gt.fixture` | 必填 `at`、`machine`。检查主角色写权限、位置和区块预算，加载目标区块并核对 3³ 全空、无方块实体和游戏实体的范围。通过 GT 机器物品原生 `placeBlockAt` 初始化，再检查实体、机器类型与所有者。每台记 28 个位置单位，拒绝跨区块边缘。 |

### 六面端口与 BioTech 对接

先用 `mtb_status` 检查 `gt.ports`，旧版主 JAR 的动作表可能尚未包含它。向已有的场景加入下列步骤。坐标对应示例中的空载 EV 能源仓。仅调用 `gt.ports` 且无独立断言时，结果是 `OBSERVED`。只读角色可以查询已加载区块，未加载会得到 `CHUNK_UNLOADED`，不支持传入 `load` 或 `side`。

```json
[
  {"id":"ev","op":"gt.ports","at":[104,120,104]},
  {"id":"tier","op":"assert.equal","field":"ev.tier.name","expected":"EV"},
  {"id":"voltage","op":"assert.equal","field":"ev.energy.inputVoltage","expected":2048}
]
```

机器身份字段与 `gt.read` 一致。面使用世界方向 `DOWN`、`UP`、`NORTH`、`SOUTH`、`WEST`、`EAST`，例如 `ev.sides.NORTH.offset` 为 `[0,0,-1]`，`opposite` 为 `SOUTH`。以下字段分开保留机器声明、此刻接口回读和证据限制。

| 字段 | 解释 |
| --- | --- |
| `facing`、`backFacing`、`mainFacing` | 前两个来自 GT 底座。基础机另读 `MTEBasicMachine.mMainFacing`，这是主纹理面。基础机的底座朝向用于输出。仓体的朝向按各自接口判断。 |
| `tier` | 仅当对象提供 `MTETieredMachineBlock.mTier` 时读取等级索引 `index`，用该版 `GTValues.VN` 和 `V` 查 `name`、`nominalVoltage`。无此字段时不按电压反推等级。 |
| `energy` | `inputDeclared`、`outputDeclared` 来自 `IGTEnet`。另列 `inputVoltage`、`outputVoltage`、`inputAmperage`、`outputAmperage`、`stored` 和 `capacity`。电压单位为 EU/包，电流为 GT 接口当前报告值。低等级总线也有名义电压，某些设备返回非零默认电流或电压哨兵值，需结合端口声明解读。 |
| `sides.<方向>.covered` 与 `energy` | `covered` 来自 `hasCoverAtSide`。在标准 [BaseMetaTileEntity](https://github.com/GTNewHorizons/GT5-Unofficial/blob/5.09.54.279/src/main/java/gregtech/api/metatileentity/BaseMetaTileEntity.java) 上，`input`、`output` 以 `inputEnergyFrom(side,false)`、`outputsEnergyTo(side,false)` 读取当刻的朝向与覆盖板检查。传 `true` 得到 `cachedInput`、`cachedOutput`。GT 底座初始化后的前 20 刻、切换朝向时或在其他实现上，这两组值可能有差异。两者都不表示已通过的 EU 流量。 |
| `sides.<方向>.items` | `inventorySize` 为库存总槽数，`count` 和 `slots` 来自 `ISidedInventory.getAccessibleSlotsFromSide` 的数量及槽号。超过 64 个时只返回前 64 个，标记 `truncated`。库存超过 1,024 格时不触发 GT 全量槽扫描，报告 `INVENTORY_LIMIT`。返回范围内的负数或越界槽号报告 `INVALID_SLOT`。六面可以重复暴露同一槽，不能按面求和。 |
| `itemRules` | 用固定版本的公开配置与已核对的类规则计算 `insertFaces`、`extractFaces` 候选方向，仅支持标准输入总线、输出总线、输入仓、能源仓和 `MTEBasicMachineWithRecipe` 的精确实现。按类型另列电路槽、过滤、单栈限制或锁定标志。附属类可以改变规则，未识别时不套用父类推断。 |
| `sides.<方向>.fluids` | `inputDeclared` 和 `outputDeclared` 为 GT 的 `isLiquidInput` 和 `isLiquidOutput`。实际暴露的罐由 `visible` 给出，格式与 `gt.read.fluids` 相同。某些无罐设备仍声明允许液体方向。多个面看到同一个罐时不能叠加容量。 |
| `unavailable`、`transfer` | 未实现或异常的子字段放在同层 `unavailable`，保留其余可读字段。无数据为 `NO_DATA`，异常只记类型。实际传输固定标注 `NOT_TESTED`。 |

对接 [BioTech 的 B3 角色表](BioTech联调.md) 时逐个使用变换后的 I、L、O、E 坐标。先以外部安装要求给出世界朝向，再取 `sides.<该方向>` 比较。示例的 LV 输入总线有 4 个常规槽，配置槽不参与物料总数。输入总线六面都可列出常规槽，但插入、取出还受正面和过滤条件约束。[标准输出总线](https://github.com/GTNewHorizons/GT5-Unofficial/blob/5.09.54.279/src/main/java/gregtech/api/metatileentity/implementations/MTEHatchOutputBus.java) 的外部插入候选为空，取出候选是正面。读取 E 仓时应核对等级、包电压和目标面的输入判定。需要检查相邻电缆或通道时，另按 `offset` 算出目标位置并显式查询，端口读数没有检查邻居。

具体栈、配方、液体种类、覆盖板、私有禁入开关和网络连接都可能进一步限制传输。端口查询不试投物品，不调用 `allowPutStack`、`canInsertItem` 或提取探针。[GT5U 的 canFill 和 canDrain](https://github.com/GTNewHorizons/GT5-Unofficial/blob/5.09.54.279/src/main/java/gregtech/api/metatileentity/CommonMetaTileEntity.java) 会进入模拟注排路径，故一并排除。此操作不能证明机器成型、供电、产出或订单交付。真实工况须另用获授权的正式设备、前后库存、逐刻能量和订单记录验证。

### 离线核对自定义角色

使用 [expect_ports.py](../tests/gt/expect_ports.py) 读取已结束任务的本地归档。无需启动游戏或递交新任务。先把独立安装图、外部角色表和机器规范转换为预期，保留其版本与摘要。工具不会从本次读数生成预期，也无法替你证明预期的独立来源。

前面的四机用例可直接使用 [ports-expected.json](../tests/gt/ports-expected.json)。若归档已经迁移，`--root` 指向含有 `runs/` 的目录。

```powershell
python -B tests/gt/expect_ports.py --root $env:MTB_ROOT --task gt01.ports --expect tests/gt/ports-expected.json
```

自定义用例按角色 ID 组织。键可以是中文或带点号的任意非空文本，与玩家 ID 无关。每个值绑定独立的场景步骤 `step`、预期世界坐标 `at` 和至少一个待比较字段 `expect`。下例假设安装图规定能源仓朝东、物品输入面朝南，坐标仅供演示。B3 使用前将坐标、方向、型号和槽位换成候选安装规范给出的值。将 JSON 保存为无 BOM 的 UTF-8 文件，例如 `private/port-plan.json`。

```json
{
  "一号仓/E": {
    "step":"probe_E", "at":[104,120,104],
    "expect":{"facing":"EAST","tier.name":"EV","energy.inputDeclared":true,
              "energy.inputVoltage":2048,"sides.EAST.energy.input":true,
              "sides.EAST.energy.output":false}
  },
  "input.2": {
    "step":"in2", "at":[104,120,100],
    "expect":{"itemRules.insertFaces":["SOUTH"],"sides.SOUTH.items.slots":[0,1,2,3]}
  },
  "coolant": {
    "step":"port-3", "at":[100,120,104],
    "expect":{"sides.UP.fluids.inputDeclared":true,"sides.UP.fluids.visible.size":1,
              "sides.UP.fluids.visible.tanks.0.capacity":16000,
              "sides.UP.fluids.visible.tanks.0.empty":true}
  }
}
```

在已有场景中用相应 ID 采样。例如 `{"id":"probe_E","op":"gt.ports","at":[104,120,104]}`。采样结束后对整个任务执行一次核对。

```powershell
python -B tests/gt/expect_ports.py --root $env:MTB_ROOT --task assembly01.probes --expect private/port-plan.json
```

- 路径可以指向 `name`、三个朝向、`tier` 的等级与名义电压、`energy` 的声明和整数读数、`itemRules` 的方向与配置，或六面中的覆盖板、能量、槽号、槽数、流体声明和可见罐。罐序号为 0 至 15，可核对 `capacity`、`empty`、`fluid.fluid` 和 `fluid.amount`。方向列表按集合比较，槽号列表保留顺序。布尔值与整数严格区分。
- 归档须保留同一任务的 `scenario.json`、`environment.json`、`summary.json` 和 `events.jsonl`。脚本核对场景字节摘要、任务与会话、GT 版本、服务端真实走刻标记、各次端口确认的顺序、tick 和数据。该检查只能发现归档内部的不一致，不能验证文件来源。原判定 `sourceVerdict` 保持不变。只核对显式列出的角色与字段。
- 标准输出是一份 JSON，包含预期文件和场景的 SHA-256。各角色报告位置、tick 和逐字段比较。全部相符返回 `MATCH` 与退出码 0。坐标或读数明确不符时返回 `MISMATCH` 与退出码 1，同时保留其他缺项。无明确差异但有缺项时返回 `UNAVAILABLE` 与退出码 2。未知面、缺失字段、槽罐列表截断、错误单位、非完成任务、无效预期或证据不一致都不能给出匹配结论。
- 这项核对可用于原判定为 `OBSERVED` 或 `PASS` 的归档。它不会改写原报告，也不会将端口匹配升级为供电、物料传输或业务通过。用 `python -B tests/gt/test_ports.py -v` 可离线复核合成数据上的匹配、差异与不可用路径。

### 发现语义

- `machines` 枚举 `GregTechAPI.METATILEENTITIES` 注册项，包括管线。按实际机器方块注册名的命名空间过滤，例如 `gregtech`。可以用 `name` 指定内部名的前缀，例如 `basicmachine.e_furnace`。共享方块的附属机器仍会位于同一方块域。机器数字 ID 仅供本版诊断。
- 协议中的 `explore` 元数据只声明 `machines` 和 `maps` 可自动生成候选探索。读取具体配方前，先从观测结果中选取精确表名。没有独立预期的候选场景保留为 `OBSERVED`。
- `maps` 枚举配方表。按默认类别的所有者模组 ID 过滤，`name` 用于内部名的前缀。返回配方条数及安培数。缺少所有者时保留空值。
- `recipes` 要求 `map` 精确表名，例如 `gt.recipe.sifter`。按输出物品的注册名域过滤，可匹配任一输出。只产流体的配方在不指定域时仍可见。配方表按名称排序，表内按类别名和注册集合顺序分页。配方表动态重载后应重新查询。
- 每刻最多检查 512 项，目标耗时 2 ms，单次底层调用不能被中途抢占。不要把 `scanned` 当成总记录数。偏移最大 1,000,000。配方报告标出 `enabled`、`hidden`、`fake`、`durationTicks`、`euPerTick`、`specialValue` 和四组物品或流体输入输出。概率基数为 10,000，`count=0` 保持原值。每组最多 16 个槽，截断时标记 `truncated`。只列主输入、主输出与 NBT 存在性。替代输入、特殊物品内容、动态配方和独立模组附加约束需要专门验证。仅发现一条配方不能确认机器已经能运行。

### 观察边界

`gt.read`、`gt.ports` 和 `gt.timeline` 不隐式加载区块，必要时先用显式 `world.load`。`energy.stored` 取 GT 的 `getStoredEU()`，可能被容量截断。电压按每包 EU 读取，平均输入输出取 GT 自身统计。部分非电气设备的输入电压会返回哨兵值。进度以 tick 计，保留负值和零值。`progress.active` 与 `progress.allowed` 分别表示当前活动与运行许可。`inventory.slots[].valid` 区分 GT 提供的有效槽标志，虚拟配置槽不能计入物品守恒。`fluids` 只读取指定面可见的 `FluidTankInfo`，最多 16 个，单位 mB。不要跨面累加同一储罐。该插件不导出用户 UUID、完整 NBT，也不改写能量、流体、库存、订单或进度。

对照 [GT5U 5.09.54.279 的底座实现](https://github.com/GTNewHorizons/GT5-Unofficial/blob/5.09.54.279/src/main/java/gregtech/api/metatileentity/BaseMetaTileEntity.java) 解读空值和单位时，注意以下边界。

- `getStoredEU()` 返回实际 EU 变量与容量的较小值。非电气设备的 `getInputVoltage()` 可能返回 `2147483647`，输出关闭时 `getOutputVoltage()` 可以是 0。电流字段取最大安培数接口。请同时查 `inputDeclared`、`outputDeclared` 和目标面的读数。单个电压数字不能证明它是能源口。
- `gt.read` 与 `gt.timeline` 的 `avgInputEUt` 和 `avgOutputEUt` 是 GT 自身的 EU/t 滑动均值。底座跳过当前数组位置，整数除法取平均。统计数组尚未建立时可返回 0。不要将均值当作逐刻的进出量。进度来自 `getProgress()` 和 `getMaxProgress()`，可能有机器特有含义。每条 `samples[].tick` 是实际采样刻，`missedTicks` 只统计相邻采样之间的间隔。
- `gt.read` 中的 `side` 只传给流体查询。默认的 `UNKNOWN` 是一次未指定面的查询，不能代表六面并集。库存分页覆盖完整库存，侧面可见槽号要查 `gt.ports`。库存和罐的 `empty` 取栈对象是否为 null。非空对象即使数量为 0 也保留原值。空数组表示接口返回零条，数组为 null 时报告不可用，数组中的空罐记录对象为 null 时标记该序号 `unavailable=true`。
- `gt.read` 和 `gt.timeline` 按数据组报告不可用，时间线在各条采样中记录。六面查询按子字段标记。遇到缺项要保留原因，不把它当成空库存、零能量或关闭的端口。

`gt.fixture` 提供受限的环境准备。它供应一件空设备，使用模拟角色登记归属，独立检查放置结果。它不测试材料扣除、真实网络登录、点击距离、UI、跨团队权限或真实电网。只允许下表的四个键，拒绝自定义 NBT、任意数字 ID 和其他机器。作业中断后先观察已有实体，不重新扣料或盲目再放。

| machine | 独立期望与来源 |
| --- | --- |
| `electric_furnace_lv` | 空载 LV 电炉，在无外部供电和无物料时不运行，[MTEBasicMachine](https://github.com/GTNewHorizons/GT5-Unofficial/blob/5.09.54.279/src/main/java/gregtech/api/metatileentity/implementations/MTEBasicMachine.java) 定义容量为 32 × 64 = 2,048 EU。 |
| `input_bus_lv` | [MTEHatchInputBus](https://github.com/GTNewHorizons/GT5-Unofficial/blob/5.09.54.279/src/main/java/gregtech/api/metatileentity/implementations/MTEHatchInputBus.java) 的 4 个常规槽和 1 个电路槽合计 5 个槽。 |
| `input_hatch_lv` | [MTEHatchInput](https://github.com/GTNewHorizons/GT5-Unofficial/blob/5.09.54.279/src/main/java/gregtech/api/metatileentity/implementations/MTEHatchInput.java) 定义容量为 8,000 × 2 = 16,000 mB，空罐。 |
| `energy_hatch_ev` | [MTEHatchEnergy](https://github.com/GTNewHorizons/GT5-Unofficial/blob/5.09.54.279/src/main/java/gregtech/api/metatileentity/implementations/MTEHatchEnergy.java) 定义输入电压 2,048 EU/包，容量 512 + 2,048 × 8 = 16,896 EU。 |

## 复测和证据

| 阶段 | 预期 |
| --- | --- |
| discovery | 只读枚举，无独立断言，应为 `OBSERVED`。 |
| fixtures | 放四台、等待 30 刻、独立读回、连续观察 8 刻、执行 14 个断言。相同请求重发只出现 4 条放置确认。 |
| occupied | 试图在 EV 能源仓处再放一台电炉，得到 `BLOCKED / GT_OCCUPIED`，坐标 `[104,120,104]`。 |
| forbidden | 非允许机器得到 `BLOCKED / INVALID_ARGUMENT`，坐标 `[108,120,108]`。 |
| reload | 进入新会话，只加载并观察已有设备，执行 12 个断言，脚本另比较名称、方块、元数据、位置和朝向。 |
| [ports](../scenarios/gt/ports.json) | 复用四台空载夹具，显式加载并等待 30 刻。28 条断言检查名称、等级、方向、电压、槽和罐。脚本另核对 4 个坐标、前后面、24 个面的偏移、覆盖板、EU 入口、流体方向声明、可见槽罐和前后读数。 |
| [ports-missing](../scenarios/gt/ports-missing.json) | 先断言 `[108,120,108]` 是空气，再查端口，预期 `BLOCKED / GT_NOT_MACHINE` 且坐标一致。只允许前 3 步被确认。 |

`--phase ports` 依次运行以上两个端口场景。若已有四台夹具，可单独运行，无需 `--gt-fixtures`。该回归使用 `world.load` 固定区块，需具备加载权限。独立预期来自上表所引的 GT5U 5.09.54.279 实现。电炉除水平主纹理面外的五个面允许输入 EU，无外部 EU 输出。EV 能源仓只在底座正面接受 2,048 EU/包，声明 2 A。LV 总线六面可见槽号 `[0,1,2,3]`，电路槽为 4。每面查询 LV 输入仓都返回同一个 16,000 mB 空罐。脚本将实际的缓存差异单列为 `cacheDifferences`，保留 `transfer=NOT_TESTED`。保留脚本退出码和输出，服务器断言与后续脚本核验的结论分别记录。

表中给出验收预期。实际通过项应以对应交付批次 `summary.json`、`events.jsonl` 和总测试记录为准。空载观察不能覆盖订单、外部供电和完整联机。

## 编译与离线检查

使用主构建准备的 Forge 1.7.10 开发依赖和 Java 8 目标字节码。执行以下命令，首行仅在缺少本地 GT 开发依赖时需要联网。构建先汇总协议表，再验证三份 GT 开发包和一份 AE2 编译依赖的 SHA-256 并编译正式 JAR。离线检查以真实 GT 与 Forge 接口、合成数据测试六面判定、异常、截断、槽号越界及实机核验脚本的拒绝路径，不启动游戏。

```powershell
python -B adapters/gt/deps.py --fetch --pack .local/gtnh.zip
python -B tools/build.py --with gt
python -B tools/contract.py --check
python -B tests/gt/check.py --jar dist/mtb_gt-0.5.0.jar
```

检查同时核对来源摘要、Java 8 字节码、SRG 关键成员、专服类边界、`mcmod.info` 和端口观察路径中禁止使用的传输与写入方法。

[固定的开发依赖及完整摘要](../adapters/gt/deps.py) 仅用于编译，不打入插件。已核对 [GT5U 5.09.54.279](https://github.com/GTNewHorizons/GT5-Unofficial/blob/5.09.54.279/LICENSE.txt)、[GTNHLib 0.11.60](https://github.com/GTNewHorizons/GTNHLib/blob/0.11.60/LICENSE.txt) 和 [ModularUI2 2.3.99-1.7.10](https://github.com/GTNewHorizons/ModularUI2/blob/2.3.99-1.7.10/LICENSE) 对应标签的 LGPL-3.0 许可证。GT5U 目标运行包 SHA-256 为 `2a41d8fb2efa751d8e00db95ad137d459526084010dac2818d8fd295c3c48071`。GT5U 源码包 SHA-256 为 `d04a26ddccd1e356440d40965886eb30c6e572ed1112da78c1eb4058ee4a7696`。不要将 dev JAR 安装到服务端。
