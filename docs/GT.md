# GTNH 2.9.3 可选适配器

`mtb_gt` 0.1.0 用于 Forge 1.7.10 专服。它从 GT5U 公开接口读取机器、配方和逐刻状态。无需修改 GT、被测模组或 MTB 核心。未安装适配器、未加载 `gregtech` 或 GT 版本不等于 `5.09.54.279` 时，不注册 GT 动作。通过 `mtb_status` 检查 `adapters.gt` 和各项 `capabilities`。

## 安装和运行

1. 按主文档创建新的本机回环隔离服，使用官方 GTNH 2.9.3 完整服务端。将 MTB 专服 JAR 和可选 `mtb_gt` JAR 放入该副本的 `mods/`，不要部署到日常服务器。客户端无需此插件。
2. 默认仅注册 `gt.discover`、`gt.read`、`gt.timeline`。准备测试夹具还需要在该隔离服 JVM 启动参数中添加 `-Dmtb.gt.fixture=true`，启用 MTB 写入并授权 `alice/server_actor`。不要将整个 `gregtech:gt.blockmachines` 放入通用建造白名单。
3. 示例使用 `[96,100,96]..[111,130,111]` 内的空地。每组选择新的测试世界和唯一运行编号。下一组不要复用上次的机器位置。
4. 正常停服后移除可选 JAR 和 JVM 参数即可卸载。插件无自有方块或世界数据，测试世界中的 GT 机器仍需 GT。测试结束后归档该工作副本。

例如，在源码根目录准备 `.local/gtnh.zip` 和两个 JAR。只有操作者已接受 [Minecraft EULA](https://aka.ms/MinecraftEULA) 时才使用以下初始化命令。第一终端保持运行，示例的 `java` 需指向适合完整 GTNH 2.9.3 Java 17–26 发行包的 JVM。

```powershell
python -B tools/instance.py init runtime/gt01 --profile gtnh --pack .local/gtnh.zip --port 25743 --eula-accepted --allow-writes --jar dist/MineTestBridge-0.1.0.jar --jar dist/mtb_gt-0.1.0.jar
python -B tools/instance.py serve runtime/gt01 --java java --writes --gt-fixtures
```

等待启动成功后，在第二终端运行以下命令。`MTB_ROOT` 指向该服的 `mtb/` 交换目录。脚本也接受 `--root`。发现阶段不会写游戏对象。夹具阶段只适用于已启用写测试的副本。

```powershell
$env:MTB_ROOT = (Resolve-Path runtime/gt01/mtb).Path
python -B tests/gt/live.py --run-id gt01 --phase discover
python -B tests/gt/live.py --run-id gt01 --phase fixtures
python -B tools/instance.py stop runtime/gt01
```

确认上次退出记录中 `clean=true` 后，在第一终端执行 `python -B tools/instance.py serve runtime/gt01 --java java --writes`。重载时保留区块加载权限，可以关闭新建 GT 夹具的开关。确认会话改变后，在第二终端执行下面两行。如果新副本使用新的交换目录，额外传入 `--before-root <重启前交换目录>`，并将当前 `MTB_ROOT` 指向新实例。跨副本重载须另外核对停服快照摘要与来源，脚本只比较会话和已观测设备。

```powershell
python -B tests/gt/live.py --run-id gt01 --phase reload
python -B tools/instance.py stop runtime/gt01
```

可通过 `mtb_run` 直接提交 [scenarios/gt](../scenarios/gt/) 的 JSON。先将 `worldSession` 替换为本次握手值，保持同一请求的身份与内容不变。证据位于交换目录下的 `runs/<runId>.<requestId>/`。重发会返回已有记录。

## 动作

所有动作均在服务端游戏线程执行。动作结构由 [gt.json](../protocol/gt.json) 定义。不可读时返回具体错误或 `unavailable`，断言缺失字段不能给出通过结论。

| 动作 | 参数和结果 |
| --- | --- |
| `gt.discover` | `kind` 取 `machines`、`maps`、`recipes`。可指定 `namespace`、`offset` 和 `limit`。默认从 0 开始，8 条，最多 16 条。结果含 `items`、`scanned`、`hasMore`，有下一页时使用 `nextOffset`。 |
| `gt.read` | 必填 `at`。按需指定 `side`，可取六向或默认 `UNKNOWN`。库存分页用 `offset` 和 `limit`，每次最多 64 个槽。返回 `xyz`、`tick`、注册名 `block`、原始 `meta`、机器逻辑名 `name`、诊断用 `metaTileId`、`facing`、`energy`、`progress`、`inventory`、`fluids` 和 `unavailable`。 |
| `gt.timeline` | 必填 `at`、`ticks`，1 至 200 次采样。每个服务端 tick 只采集一次，记录各 `samples[].tick`、`energy` 和 `progress`。遇到替换、失效或未加载时停止。检查 `missedTicks`，不补造缺失样本。 |
| `gt.fixture` | 必填 `at`、`machine`。检查主角色写权限、位置和区块预算，加载目标区块并核对 3³ 全空、无方块实体和游戏实体的范围。通过 GT 机器物品原生 `placeBlockAt` 初始化，再检查实体、机器类型与所有者。每台记 28 个位置单位，拒绝跨区块边缘。 |

### 发现语义

- `machines` 枚举 `GregTechAPI.METATILEENTITIES` 注册项，包括管线。按实际机器方块注册名的命名空间过滤，例如 `gregtech`。可以用 `name` 指定内部名的前缀，例如 `basicmachine.e_furnace`。共享方块的附属机器仍会位于同一方块域。机器数字 ID 仅供本版诊断。
- 协议中的 `explore` 元数据只声明 `machines` 和 `maps` 可自动生成候选探索。读取具体配方前，先从观测结果中选取精确表名。没有独立预期的候选场景保留为 `OBSERVED`。
- `maps` 枚举配方表。按默认类别的所有者模组 ID 过滤，`name` 用于内部名的前缀。返回配方条数及安培数。缺少所有者时保留空值。
- `recipes` 要求 `map` 精确表名，例如 `gt.recipe.sifter`。按输出物品的注册名域过滤，可匹配任一输出。只产流体的配方在不指定域时仍可见。配方表按名称排序，表内按类别名和注册集合顺序分页。配方表动态重载后应重新查询。
- 每刻最多检查 512 项，目标耗时 2 ms，单次底层调用不能被中途抢占。不要把 `scanned` 当成总记录数。偏移最大 1,000,000。配方报告标出 `enabled`、`hidden`、`fake`、`durationTicks`、`euPerTick`、`specialValue` 和四组物品或流体输入输出。概率基数为 10,000，`count=0` 保持原值。每组最多 16 个槽，截断时标记 `truncated`。只列主输入、主输出与 NBT 存在性。替代输入、特殊物品内容、动态配方和独立模组附加约束需要专门验证。仅发现一条配方不能确认机器已经能运行。

### 观察边界

`gt.read` 和 `gt.timeline` 不隐式加载区块，必要时先用显式 `world.load`。`energy.stored` 取 GT 的 `getStoredEU()`，可能被容量截断。电压按每包 EU 读取，平均输入输出取 GT 自身统计。部分非电气设备的输入电压会返回哨兵值。进度以 tick 计，保留负值和零值。`progress.active` 与 `progress.allowed` 分别表示当前活动与运行许可。`inventory.slots[].valid` 区分 GT 提供的有效槽标志，虚拟配置槽不能计入物品守恒。`fluids` 只读取指定面可见的 `FluidTankInfo`，最多 16 个，单位 mB。不要跨面累加同一储罐。该插件不导出用户 UUID、完整 NBT，也不改写能量、流体、库存、订单或进度。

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

表中给出验收预期。实际通过项应以对应交付批次 `summary.json`、`events.jsonl` 和总测试记录为准。空载观察不能覆盖订单、外部供电和完整联机。

## 编译与离线检查

使用主构建准备的 Forge 1.7.10 开发依赖和 Java 8 目标字节码。执行以下命令，首行仅在缺少本地 GT 开发依赖时需要联网。第二行验证三份 SHA-256、编译 GT 插件与实际接口，再执行 Java 协议和 Python SDK 校验，不启动游戏。

```powershell
python -B adapters/gt/deps.py --fetch
python -B tests/gt/check.py
python -B tools/build.py --with gt
python -B tests/gt/check.py --jar dist/mtb_gt-0.1.0.jar
```

后两行用于构建正式可安装 JAR，并核对来源摘要、Java 8 字节码、SRG 关键成员、专服类边界及 `mcmod.info`。

[固定的开发依赖及完整摘要](../adapters/gt/deps.py) 仅用于编译，不打入插件。已核对 [GT5U 5.09.54.279](https://github.com/GTNewHorizons/GT5-Unofficial/blob/5.09.54.279/LICENSE.txt)、[GTNHLib 0.11.60](https://github.com/GTNewHorizons/GTNHLib/blob/0.11.60/LICENSE.txt) 和 [ModularUI2 2.3.99-1.7.10](https://github.com/GTNewHorizons/ModularUI2/blob/2.3.99-1.7.10/LICENSE) 对应标签的 LGPL-3.0 许可证。GT5U 目标运行包 SHA-256 为 `2a41d8fb2efa751d8e00db95ad137d459526084010dac2818d8fd295c3c48071`。GT5U 源码包 SHA-256 为 `d04a26ddccd1e356440d40965886eb30c6e572ed1112da78c1eb4058ee4a7696`。不要将 dev JAR 安装到服务端。
