# GTNH 2.9.3 原速供电与加工

这条用例检验一台 LV 电炉在相邻真实 GT 电池箱供电时能否烧出一件普通石头。只需独立专服、主 JAR 和同版 `mtb_gt`。设备准备由有写权限的 `server_actor` 完成。供电、配方处理和出料依靠 GT 自然更新。验证范围止于电炉输出槽，未接传输管线或外部仓库。

## 基本供电动作

断供、恢复、8 件短批和物流堵塞见[工业故障链](GtFaults.md)。

| 动作 | 输入与权限 | 作用 |
| --- | --- | --- |
| `gt.powerSetup` | 必填 `at`，可选布尔 `emptyBuffer` 、`fullStack` 与 `shortBatch`，启用 `--gt-fixtures`、`--writes`，主角色有写权限，允许 `minecraft:cobblestone` | 在指定位置安装一台 LV 电炉，东侧安装向西输出的 LV 2×2 电池箱。向箱内准备四枚各 100,000 EU 的 LV 锂电池，向电炉上面允许的输入槽准备一个圆石。返回当刻双端实测及 `fixture` 明细。 |
| `gt.powerRead` | 仅 `at`，同 `gt.read` 一起注册，不依赖上述开关 | 在同一专服刻读取电炉及其东邻电池箱。两个位置须已加载。每次计两个位置，不创建角色、设备或区块租约。 |
| `gt.powerConnect` | `at`，夹具权限 | 仅对同一任务刚装的空电池箱一次性放入四枚电池，拒绝更换过的机器。 |
| `gt.waitFull` | `at`、`ticks`，只读 | 逐刻检查输出为 64 件且机器空闲，最多 12,000 刻，含首次采样预留 2 × (ticks + 1) 位置预算。 |
| `gt.powerFeed` | `at`，夹具权限 | 仅同一任务已自然产出 64 块石头、输入已空且空闲时，向输入槽补一个圆石。每条新线限一次。 |

`emptyBuffer=true` 时初始不放电池。`fullStack=true` 时初始投料为 64 件。两者默认均关闭，所有操作均不写产物槽。设备身份与最近一次成功准备绑定。重启后只读，禁止凭坐标向任意既有设备加料。`gt.powerRead` 与 `gt.waitFull` 所用容量、方向、库存与 EU 均来自本刻游戏对象。

准备动作先检查以电炉为原点 X −1 至 +2、Y 和 Z 各 −1 至 +1 的 36 格，要求同一区块、全空、无方块实体和游戏实体。共预扣 40 个位置，包括安装和最终回读。设备物品、锂电池、原料、朝向、数量均限固定组合，不接受任意机器 ID、NBT、能量或加工参数。设备经 GT 的 `ItemBlock.placeBlockAt` 放置。备料在 `ISidedInventory.canInsertItem` 许可后写入对应初始槽。此路径不能证明联网玩家可付费放机或经 GUI 插入物品。

开始前以原版 `minecraft:cobblestone:0` 一件烧成 `minecraft:stone:0` 一件为独立预期。GT 实际熔炼查询不一致时中止并报告 `GT_RECIPE_MISMATCH`。若安装中途失败，可能留下部分装置或供料。保留回执及现场，禁止自动重试。原请求重查用原任务号。新请求再次安装会遇到 `GT_OCCUPIED`，不会给原机器补充能量。

## 验证步骤

沿用[云端任务单](tests/Gemini-复测任务.md)已核验的发布包、EULA、内存预检和共享锁函数，使用包含本功能的候选。预留 [103,111,103] 至 [106,113,105]。第一轮先执行 [power.json](../scenarios/gt/power.json)，再运行 [占用负例](../scenarios/gt/power-occupied.json)。

```bash
initialize_server "$W/lv" gtnh 25841 --jar "$GT"
run_lab "$W/lv" "$J21" lv1 --gt-fixtures \
  --case scenarios/gt/power.json \
  --case scenarios/gt/power-occupied.json,BLOCKED,GT_OCCUPIED
python3 -B tests/gt/power_audit.py --root "$W/lv/mtb" --power lv1.power
```

首轮应有 19 个断言，初始电池箱 400,000 EU、电炉 0 EU、一个输入、空输出。读取 200 刻电炉时间线，再等待 160 刻，核对输入清空、输出一件无 NBT 的普通石头、机器已恢复空闲。负例预期为 `FINISHED / BLOCKED`，错误步骤 `deny`、坐标 [104,112,104]。仅在首轮证据完整、确认干净停服后重启同一副本。第二轮不启用 GT 夹具开关。

```bash
run_lab "$W/lv" "$J21" lv2 --case scenarios/gt/power-reload.json
python3 -B tests/gt/power_audit.py --root "$W/lv/mtb" --power lv1.power --reload lv2.power-reload
python3 -B tools/audit_lab.py --work "$W" --release RELEASE.json --expect lv1 lv2 --out "$R/lv-audit"
```

[重读场景](../scenarios/gt/power-reload.json) 的 `world.load` 仍需普通写权限。等待 50 刻后核对 11 个断言，包括方向、交付物与剩余电量。专项审计还要求同一实例、同一构建及不同会话、同一设备身份和输入输出槽内容。它只读归档，不提交任何动作。出现 `REVIEW` 时保留原始判定并检查归档与时序，不能将无进度见证的时间线当作通过。

## 能量和时间证据

- `source.totalEU` 来自 `MTEBasicBatteryBuffer.getStoredEnergy()[0]`，包含电池与内部缓存。不要再次加上 `source.internalEU`。电炉 `machine.rawEU` 来自 `getEUVar()`，可能暂时比标称 2,048 EU 多一个 32 EU 包。顶层 `totalEU` 是两端之和。
- 固定的 [GT5U 5.09.54.279 FurnaceBackend](https://github.com/GTNewHorizons/GT5-Unofficial/blob/5.09.54.279/src/main/java/gregtech/api/recipe/maps/FurnaceBackend.java) 使用 128 刻、4 EU/t 作为基础配方。工作负载至少 512 EU。实际机器可能按 GT 的超频规则缩短周期。场景要求总能量减少 512 至 10,000 EU，上界是本次单件测试的异常防线。不能据此认定精确配方耗电或损失率。
- 归档工具检查 200 个连续样本，要求完整的 128 刻加工轨迹、未饱和区间逐刻缓存差与 32 EU 包一致。用 4 EU/t × 128 与实测缓存净增推算接收包数。供电端净减少扣除推算输入量得到供电侧额外消耗。该值未分离放电、转换与其他损耗，传输损失仍记 `NOT_ISOLATED`。两个端点直接相连，不能推断电缆传输损失。
- 初始电池箱的备料方法参考 BioTech 的原速 LV 筛选机夹具。场景不包含 BioTech 配方或业务代码。已提供[无电起步](../scenarios/gt/power-empty.json)、[满仓](../scenarios/gt/power-full.json)及[满仓重读](../scenarios/gt/power-full-reload.json)。按[完整用例](tests/1.0.0-修订复测.md)执行后加 `--faults` 审计。运行中切断供电与漏斗卸料分组复核。

离线执行 `python -B tests/gt/check.py --jar dist/mtb_gt-1.0.0.jar`。检查器验证权限、边界、动作参数、编译、字节码与合成回执。实机结论只认对应提交的游戏归档。
