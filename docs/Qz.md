# Qz Architect 适配与复验

MTB 原生建造使用通用清单，适合准备场地。验证 Qz 请使用本页的独立路径。两者共用按模型坐标读取实际世界的 `blueprint.verify`。PNG 可读、投影建立、屏幕可见、实际施工、重进保留和机器成型是六项独立结论。

## 上游版本与许可

2026-12-20 核对官方 GitHub 标签、源码与发布物。下列源代码库均采用 MIT。MTB 通过公开 Java 类型调用这些项目，发行包不包含 Qz、UILib、字体、UniMixins、整合包或私有蓝图。

| 项目及固定源码 | 核对到的能力 |
| --- | --- |
| [Qz-Architect Core beta2](https://github.com/QuanhuZeYu/Qz-Architect/tree/756bc4764af130c1bbd10ac22359e42c8e11e048) | PNG 与分区本体读写、语义提供者、空间变换、材料、施工状态。生产目标 Java 8。 |
| [Minecraft 宿主 beta2](https://github.com/QuanhuZeYu/Qz-Architect-Minecraft/tree/e647a52fc2902bdf70c3b0d0e64c2497560a917f) | 首批卡片的制作版本。此版使用 UILib beta6。保留发布 JAR 进行离线对照。 |
| [Minecraft 宿主 beta3](https://github.com/QuanhuZeYu/Qz-Architect-Minecraft/tree/bf69046893534a6c4be3a71cd634cc03343430ce) | 安装目标 Forge 1.7.10。内含 Core beta2。专服按登录用户同步卡片、实例、材料和进度。 |
| [Qz-Architect-GTNH beta2](https://github.com/QuanhuZeYu/Qz-Architect-GTNH/tree/315daf4c31ef6684f9bccf848bb4b381b6bea90d) | 可选工业与建筑两个扩展。通过 ContentSemanticsProvider、ArchitectHostExtension 与 ArchitectClientExtension 注册。上游 README 面向 GTNH 2.9.0，2.9.3 另行验证。 |

[完整 SHA-256 清单](../adapters/qz/deps.lock.json) 含两个宿主、UILib 三件套、Compat、UniMixins 和两个扩展。UILib、Compat 自有代码 MIT，所含字体、第三方库另有许可。UniMixins 0.3.1 的 `META-INF/licenses/` 分模块列出 Unlicense、MIT、LGPL 等。GTNH 扩展另附 MalisisDoors 的声明。不要混合发布这些二进制。

## 依赖和安装

先按 [客户端配对](Client.md) 创建双方独立测试目录。以下命令从项目根运行。变量 `$srv` 和 `$cli` 指向 MTB 专服和配对客户端的游戏根，`$fixtures` 指向含 index.json 的私有样本根。双方都需要操作者准备的隔离标记。只能在停机时部署。

1. 先跑无 Qz 基线。可选适配器使用 `python -B tools/build.py --with qz` 构建，自动包含客户端适配器。源码构建在 `.local/qz/` 查找宿主和 `uilib/` 内的三件套。可直接使用发行包内对应 MTB JAR。准备依赖可手工按下列链接取得，或运行 `python -B adapters/qz/check_deps.py --fetch` 从对应的官方 GitHub 发布页取回缺失文件。此命令只写入本项目的 `.local/qz/`，核对固定 ZIP 与 JAR 摘要，不自动安装。按需加 `--historical`、`--lwjgl3` 和 `--extensions`。不加 `--fetch` 时只查本地文件。
2. 在两端的 mods 内各装一份 [建筑师 beta3](https://github.com/QuanhuZeYu/Qz-Architect-Minecraft/releases/tag/0.1.0-beta3)、[UILib 5.0.0-beta7 1.7.10 完整包](https://github.com/QuanhuZeYu/Qz-UILib/releases/tag/5.0.0-beta7) 中的三个 JAR 和 [UniMixins 0.3.1](https://github.com/LegacyModdingMC/UniMixins/releases/tag/0.3.1)。GTNH 2.9.3 已带后者。LWJGL3 或 GTNH 另装 [Compat 1.0.0-beta4](https://github.com/QuanhuZeYu/Qz-UILib-Compat/releases/tag/1.0.0-beta4)。T01、T02 使用原版材料，无需工业和装饰扩展。
3. 安装 `mtb_client-0.1.0.jar`、`mtb_qz-0.1.0.jar` 到两端，`MineTestBridge-0.1.0.jar` 仅专服。专服允许回环白名单内的真实客户端测试角色 `viewer` 使用生存模式。启动配对客户端时显式启用 `--allow-actions`。保持专服 Qz 的 upload、survival 开启。不要更改领地权限或赋予玩家管理员身份来掩盖权限失败。
4. 核对依赖并暂存原件。GTNH 或 LWJGL3 的下面两个 check_deps 命令追加 `--lwjgl3`。只安装宿主 beta3。历史 beta2 阅读器放在游戏之外。

```powershell
$fixtures = 'private/MTB-v1/fixtures'
python -B adapters/qz/check_deps.py --installed "$srv/mods"
python -B adapters/qz/check_deps.py --installed "$cli/mods"
python -B adapters/qz/cards.py stage --fixtures $fixtures --server $srv --client $cli --cards T01 T02
```

客户端使用 `qz-architect/cards/<index.filename>`，专服适配器的独立输入副本使用 `mtb-qz/cards/<id>.png`。暂存前核对 `hashes.json`、索引、PNG 的 SHA-256 和两个实例根的隔离标记，拒绝重定向目录。同名同摘要可复用，冲突时停止。正式施工时仍由 Qz 的远端会话按卡内身份决定上传或复用，MTB 不写 Qz 的玩家存储。重新编码 PNG 可能丢失载荷。

## 离线解码

JDK 17+、Python 3.11+、运营方核对过的 Qz 发布 JAR 及 Gson 2.2.4 即可。完整发行宿主已内置 Core。Java 读取器通过 PngCardReader、PngCardRewriter.verify、BodyReader、ContentSemantics 与 ForgeVanillaStateCodec 读回每个位置。Python 另从 model.json 与 mapping.json 展开坐标和材料，逐格比对，检查卡内 UUID、载荷摘要、卡片 SHA-256、尺寸、分页、引用和保留格数量。校验时不启动游戏。

```powershell
python -B adapters/qz/cards.py verify --fixtures $fixtures --jar .local/qz/qz_architect-0.1.0-beta3.jar --gson .local/deps/gson-2.2.4.jar --out .local/qz/decode-beta3.json
python -B adapters/qz/cards.py verify --fixtures $fixtures --jar .local/qz/qz_architect-0.1.0-beta2.jar --gson .local/deps/gson-2.2.4.jar --out .local/qz/decode-beta2.json
python -B -m unittest discover -s tests/qz -v
```

初次离线核对结果如下。原始 JSON 放在本地 `.local/qz/`，不提交私有几何及原卡。

| 发布 JAR | 原始 PNG | 比对位置 | 实体位置 | 保留位置 | 差异 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 0.1.0-beta2 | 19 | 5,899,164 | 370,102 | 5,529,062 | 0 |
| 0.1.0-beta3 | 19 | 5,899,164 | 370,102 | 5,529,062 | 0 |

独立坐标测试还覆盖 19 张卡 × 4 种旋转 × 3 种镜像设置 × 2 种锚点，共 141,579,936 次位置判定。可在安装包与源码齐备时复测。

```powershell
$cp = 'dist/mtb_qz-0.1.0.jar;dist/MineTestBridge-0.1.0.jar;.local/qz/qz_architect-0.1.0-beta3.jar;.local/deps/gson-2.2.4.jar'
javac --release 8 -encoding UTF-8 -proc:none -cp "$cp" -d .local/qz/transform tests/qz/CheckTransforms.java
$cards = Get-Content "$fixtures/index.json" -Raw -Encoding utf8 | ConvertFrom-Json
$params = foreach ($card in $cards) { "$fixtures/$($card.id)/original.png"; $card.sha256 }
java -Xmx384m -cp "$cp;.local/qz/transform" mtb.qz.CheckTransforms @params
```

## 一次提交完整场景

先启动隔离专服，再启动同一会话的配对客户端。下面的测试脚本和 SDK 共享协议。默认以会话前缀、卡号和模式生成任务编号。重发相同脚本会返回原任务。换坐标或调整参数时指定新的 `--run-id` 并用新场地。无需逐帧截图。需要视觉核对时另显式开启客户端截图权限并加 `--capture`。

```powershell
python -B scenarios/qz/run.py T01 --fixtures $fixtures --root "$srv/mtb" --samples 40
python -B scenarios/qz/run.py T02 --fixtures $fixtures --root "$srv/mtb"
python -B scenarios/qz/run.py T01 --fixtures $fixtures --root "$srv/mtb" --mode damage --at 304 80 128
python -B scenarios/qz/run.py T02 --fixtures $fixtures --root "$srv/mtb" --mode shortage --at 400 80 128
python -B scenarios/qz/run.py T02 --fixtures $fixtures --root "$srv/mtb" --mode project --anchor 2 0 4 --at 612 80 128 --mirror x --rotation 270
```

默认在 [128,80,128] 测试旋转 90° 的 T01，在 [208,80,128] 测试 T02。机位由场景准备，位于南侧，以第一人称向北俯视。T01 检查 19×11×13、979 个实体位置和 7 种材料。T02 保留一个障碍，原卡的 53 个占位与净空要求分开核验。damage 模式在施工后移除一个已知方块并要求返回准确坐标，现场保留。shortage 模式在准备物资时少发一件，要求真实 Qz 缺料计数和世界扫描都报告缺一格。

仅投影的 `--mode project` 在新空场建立投影，确认采样后移除本次空材料实例，不补料、不施工。施工模式保留实例。正常保存、停服、使用同一测试世界的新工作副本重启，重新连接相同身份。使用首轮施工脚本末行的 instance UUID。重进核对同一张卡、同一实例、尺寸与变换及独立世界扫描，不重新放置、补料或施工。

```powershell
python -B scenarios/qz/run.py T01 --fixtures $fixtures --root "$srv/mtb" --mode reload --instance $instance
```

用 `--export <新文件>` 离线生成场景。传入实际 `--session` 后可通过 `mtb_run` 提交同一份 JSON。使用 `mtb_result` 等待，`mtb_report` 读取结果。仅测卡片时可用 `--mode read`，该路径不需要在线客户端。

完整样本矩阵需要在暂存时省略 `--cards`，T01、T02 之外的场景另指定新场地 `--at X Y Z`。实机还受客户端视距、Qz 宿主限额、背包和操作者设定的世界范围约束。离线生成与 SDK 校验覆盖以下范围。

| 模式 | 脚本覆盖 | 限制 |
| --- | --- | --- |
| read | 全部 19 张 | 只读原 PNG 并核对模型摘要和统计 |
| project | 全部 19 张 | 18 张可前后逐格比较。A09 两次扫描超出单任务 4,194,304 格预算，改为检查投影后全部 3,477,969 格为空，只证明最终空场。请选择低于 34 的起始 Y，保证测试机位不超出默认上限 |
| build | 全部 19 张 | 17 张可单任务。C01、A09 的完整验证须由 `suite.py` 执行。T03、T04 没有保留格，不放标记 |
| damage、shortage、reload | 17 张支持前两者，18 张可生成重进脚本 | 故障测试排除 C01、A09。A09 重进全图复核超过单任务预算。C01 单独生成的重进场景需要与原始测试的保留标记约定一致 |

### 多卡执行与多批补料

先停机，用上面的暂存命令省略 `--cards` 以准备 19 张原卡。以下示例先导出整套场景及其 SHA-256 清单，再选择四张实机执行。导出目录必须是新目录。若使用相同测试世界，更新位置时同时更换 `--run-id`。

```powershell
python -B scenarios/qz/suite.py --export .local/qz-suite --mode build --samples 40
python -B scenarios/qz/suite.py --root "$srv/mtb" --mode build --cards T03 T04 T05-01 T00 --samples 40 --run-id batch1
python -B scenarios/qz/run.py T02 --root "$srv/mtb" --at 660 80 128 --batch-items 20 --supply-mode slots --run-id batch2
```

使用默认的 `export-only` 会话与默认角色导出后，可在不启动游戏的情况下再次调用发行 JAR 内的 Java 解析器与公共契约，检查每个文件摘要、参数、角色、坐标、步数和预算。此测试假定动作已注册，实际服务器仍要检查可用性和授权。19 卡施工矩阵启用每阶段 40 个采样后，23 个任务通过两端离线校验，最长 418 步。

```powershell
$cp = 'dist/MineTestBridge-0.1.0.jar;.local/deps/gson-2.2.4.jar'
javac --release 8 -encoding UTF-8 -proc:none -cp "$cp" -d .local/qz/transform tests/qz/CheckSuite.java
java -Xmx384m -cp "$cp;.local/qz/transform" mtb.qz.CheckSuite .local/qz-suite
```

- `suite.py` 按体积由小到大顺序提交。默认左上角为 [704,80,800]，每行 5 张，间距 224。使用 `--origin X Y Z` 指定另一片空场。只选子集仍使用原卡的稳定槽位。高卡自动降低地面，机位按包围盒计算。场地须为隔离空场，超大卡受实际视距限制，单一机位未必包含整张投影。空场检查失败时不自动清空。
- 默认生成 19 张卡共 23 个任务。命令仅在所有所选任务和独立审计都成功时以成功退出码结束。出错停止后续提交，输出已执行任务、首个偏差和未执行卡号。等待超时后不可自行换编号重试，应先检查原任务。使用 `--mode read` 仅查原卡，使用 `--mode project` 不补料、不施工。
- 能用单背包的场景维持原请求格式。其余按已解码材料顺序分批，每批先核对空槽、堆叠上限和累计预算，收到实际 Qz 补料回执后再比较背包。每一批均须清零，累计数对不上即阻止后续发料和施工。可手动设定 `--batch-items` 为 1 到 2,304，最多 200 批。材料种类增加时需要给不足整组的物品预留空槽。
- T00 的 6,823 件用 6 批。A02、T07、C02、C01、A09 分别为 32、23、25、28、145 批。批次数来自原卡材料统计，不能据此判定宿主允许施工。
- `--supply-mode replenish` 使用宿主的 `replenishMaterials` 自动算料，`--supply-mode slots` 使用宿主界面的 `fillMaterial` 逐槽装填。这两种生存操作均由 Qz 从玩家背包向自己的库存转移实物，MTB 不拼装 Qz 物品键。默认 `auto` 对达到 400,000 格的正常施工选择逐槽，其他使用自动算料。阈值依据首轮 A02 的 32 批自动算料累计等待 4,156 个服务端 tick 设定，旨在避免每批重复计算整图需求。对照两条路径时需换任务编号、选新空场、执行相同的独立验收。逐槽路径无法单独证明自动算料能力。
- `--build-view auto` 对达到 400,000 格的施工先在目标机位采样投影，再让同一生存玩家到相距 192 格的观察平台。服务端用任务票据持有施工区，在正常权限下向 Qz 申请施工。建议服务端和客户端视距均为 4，当前未对更大视距调优。启用 `--samples` 或 `--capture` 时，施工完毕后才返回原机位并等待 80 tick。仅测逻辑时不返回。可选 `near` 复验现场同步压力，或 `standby` 强制分离机位。远端机位无法证明玩家在工地旁边时的直播帧率。
- C01 和 A09 使用串联的空场扫描、正式施工、逐格净空复核三个任务。首尾分别执行一次稀疏模型扫描，不放保留格标记。宿主作业以原版逐 tick 方式执行，分段报告进度。这里不单独验证投影期间的短暂世界变化，不执行额外整图 `reviewSite`。中间任务的 PASS 只代表施工回执通过，须由 `suite.py` 或 `audit.py` 核对同一会话的前后报告。手工复验传中间任务目录，工具会读取同级 `-before`、`-after`。大卡受宿主的快照额度、票据数、网络和时间限制，测试不会自动调整这些上限。

## 动作与证据

[参数表](../protocol/qz.json) 中每个操作均有固定字段。每个任务绑定一张卡和一个实例。由服务端校验会话、权限、卡片 SHA、可写材料、世界坐标、预算及真实角色。不同任务间只允许 `qz.reopen` 只读重新关联指定身份的投影。Qz 专服的最终授权仍由其原生玩家、领地、维度、实例归属与材料规则裁决。

| 动作 | 实际入口 | 可验证事实 |
| --- | --- | --- |
| qz.read | 原始 PNG 的只读后台解码 | card + sha256 绑定原图，输出 identity、sizeXYZ、solid、preserve 及 materials |
| qz.project | ToolSession.place、transform，ClientInstanceWorkspace.select、SiteProjection.start | 客户端按公开协议上传或复用卡片，确认服务器同步实例。at 默认对齐变换后最小角。可改用 anchor 局部格对齐。先局部镜像 x/z 再顺时针旋转。visibleWindow 是客户端投影检查窗口，不能单独证明屏幕效果 |
| qz.provision | MTB 夹具向授权测试玩家空槽发料 | 每次最多一背包，batchItems 设置分批件数，首次的 deficit 表示故意缺少件数。拒绝覆盖已有材料，返回批次、累计和剩余数量。没有直接填写 Qz 实例库存 |
| qz.prepare | ToolSession.materials、replenishMaterials 或 fillMaterial | 先核对本任务的 qz.provision 批次与当前背包，拒绝带标签的同类物资。默认自动算料。bySlot=true 时验证槽号、完整身份、数据值和数量，逐槽等待宿主返回新版本。读取专服玩家前后计数和宿主回执 |
| qz.construct | ToolSession.build、constructions | 正式生存作业。记录进度样本、施工状态、使用及退回物资、未确定数、缺料与问题位置。终态后用 blueprint.verify 另行复核 |
| qz.inspect | ToolSession.reviewSite | Qz 整图复核，等待 processed 达到 total。与独立扫描分列 |
| qz.reopen | ToolSession.instances 及投影视窗 | 核对相同实例、用户、卡片和变换。只允许后续复核 |
| qz.remove | ToolSession.remove | 只允许本任务创建且已清空材料的实例。世界方块保留 |

投影前用 `blueprint.capture` 固定玩家视野内测试体积的独立基线。投影后先以 `unchanged=true` 复查世界，再以 `baseline` 核对施工后的每格材料与保留位。模型坐标来自独立清单，Qz 施工数据来自原 PNG。

## 本机实测与结果复核

首轮使用隔离专服与经白名单登录的生存客户端。Minecraft 1.7.10、Forge 10.13.4.1614、Java 8、Qz Architect 0.1.0-beta3、UILib 5.0.0-beta7、UniMixins 0.3.1。以下数据来自精简 Forge 组合，不能据此推断装有 GTNH 所有模组时的结果。

| 任务 | 断言 | 结果与故障定位 |
| --- | ---: | --- |
| qzread01.T01-read | 4 | 专服读取原卡，979 实体、1,738 保留、7 种材料 |
| qzlive01.T01-build | 28 | 旋转 90°。正常消耗 979 件，独立扫描 2,717 格，差异 0 |
| qzlive01.T02-build | 31 | 正常消耗 53 件，独立扫描 125 格，差异 0。对同一现场另查净空，唯一障碍在 [209,81,128] |
| qzlive01.T01-damage | 31 | 完成施工后移走一格石砖，独立扫描唯一缺失 [322,80,132] |
| qzlive01.T02-shortage | 26 | 只发 52 件。补料 PARTIAL，作业 COMPLETE_WITH_ERRORS。Qz 与独立扫描均定位到 [402,84,132] 的染色硬化黏土缺失 |
| qzlive02.T01-reload | 17 | 跨进程读取同一实例、卡片与变换，2,717 格完整 |
| qzlive02.T02-reload | 20 | 跨进程读取同一实例，125 格完整，净空障碍位置一致 |
| qzremove.T02-project | 12 | 局部锚点 [2,0,4] 对齐 [612,80,128]，沿 X 镜像并旋转 270°。前后 125 格一致，已移除空投影 |
| qzread03 全套 19 张 | 76 | 专服读取全部 19 张，累计 6.969 秒。身份、摘要、分页、记录、尺寸和每种材料数量均与同版本离线解码一致 |
| qzset1.T03-build、T04-build | 各 28 | 无保留格，均消耗 27 件，每卡 27 格无差异 |
| qzset1.T05-01-build | 30 | 消耗 107 件，125 格无差异 |
| qzset1.T00-build | 32 | 正式施工 334 tick，整任务 46.339 秒。6 批共消耗 6,823 件，81,770 格零差异，74,947 个保留格不变 |
| qzset2.T01-build、T02-build | 28、31 | 另选场地复跑，979、53 个实体与保留位全部匹配 |
| qzset2.T05-02 至 T05-08 | 各 30 | 7 款高度共 3,675 格完整，逐卡核对补料和保留位 |
| qzset2.T06-build | 30 | 消耗 1,570 件，7,225 格无差异 |
| qzset2.A02-build | 32 | 32 批自动算料，正式施工 1,829 tick。整任务 355.573 秒，42,042 个实体和 422,331 个保留位全部匹配 |
| qzslots1.T02-build | 33 | 官方逐槽装填路径共 3 批，20、20、13 件。逐一比对 11 个来源槽和回执，125 格无差异 |
| qzreload3.A02-reload | 17 | 另一次重启后按原实例找回投影，原卡、变换和 464,373 格均与首轮相符 |

### T07 首次施工中断

`qzset3.T07-build` 使用近场机位。23 批 559 槽共装入 35,282 件。Qz 的 `ForgeLink.flush` 因连续 600 次等待分片回执而超时，专服日志报告 `closeReason=STOPPED`，当时已处理 235,243 / 464,373 格、放置 18,007 件。游戏连接仍在，旧适配器继续等待。该尝试已取消，结论为 BLOCKED，保留冷快照。无法仅从该异常判断客户端停顿的根因。

新版适配器在专服 tick 直接检查宿主公开的 `ForgeLink.ready()`。游戏连接仍开但 Qz 已关闭时，未决操作返回 `QZ_CHANNEL_CLOSED`；发送前即不可用返回 `QZ_CHANNEL_UNAVAILABLE`。错误详情保留实例、发料累计、最后确认转移量和可读的当前背包。不会自行发包确认、重建投影或重试施工。

若要独立检查该次失败世界，只能使用事发时冷快照的工作副本。如未准备副本，先用 `--export <新文件>` 离线生成检查脚本。原始失败任务必须保有完整摘要和输入。下列 `$incident` 指向从事发快照恢复的隔离游戏根，`$failed` 指向失败任务证据目录。禁止用新空世界代替事发副本。

```powershell
python -B scenarios/qz/postmortem.py $failed --root "$incident/mtb" --fixtures $fixtures
```

此脚本只允许加载并扫描待测体积、读取已知标记；没有任何补料、施工或修复动作。输出 OBSERVED 及缺失坐标，不推断库存守恒或保留格完整性。新开一轮测试必须使用新编号和独立空场。

首轮未暂存 T03，`qzsmall.T03-build` 在读取阶段返回 `QZ_CARD`，未放置或发料。停机后补齐原卡并以新编号重跑，保留原始阻断记录。T00 前五批每批 1,216 件，宿主均回报 PARTIAL。第六批剩余 743 件，回报 OK。逐批对照库存增减和最终 14 种物资的实际消耗，作业 14 个进度采样点随报告保存。

T00 的机位任务原点是 [1376,80,1248]。T02 区域以局部 [5,1,20] 起，独立模型 125 格全等。该次未旋转，K 的本地 [7,1,24] 对应世界 [1383,81,1272]，按外观卡放置红石块。BioTech 功能副本需跳过整个 5³ 体积，并用真实机器角色映射安装控制器和各仓口。外观施工无法验证机器成型。

缺料场景通过表示成功发现预设故障。检测建筑完整性应读取 `scan`，并检查预期的缺料数。Qz 自身 `reviewSite` 在这批卡上将保留格中的空气计入 missing、标记石块计入 occupied。例如施工完整的 T01 有 979 matching、1,737 missing、1 occupied。施工统计 `already=1738`，独立读取保留格与基线相同。只看 `review.client.missing` 会把留空位置误报为损坏。

每阶段分别采样 40 个已完成的服务端 tick 和 40 个客户端帧。下表给出 p95 毫秒值，按空场、投影、完工排列。窗口为 1024×640，第一人称，视距 4，限帧 60，垂直同步关闭，Intel Arc B390。单轮短采样只校验取样链路，不能据此给出性能阈值或跨机器排名。

| 卡片 | 服务端 tick p95 | 客户端帧间隔 p95 |
| --- | --- | --- |
| T01 | 1.121 / 0.745 / 1.487 | 23.346 / 19.540 / 18.912 |
| T02 | 1.412 / 0.802 / 0.549 | 18.926 / 18.641 / 19.468 |
| T00 | 0.689 / 0.788 / 0.902 | 21.023 / 21.726 / 18.850 |
| A02 | 0.759 / 0.724 / 0.339 | 22.475 / 19.923 / 567.554 |

A02 完工后 40 帧的中位数为 17.886 毫秒，最大为 1,440.896 毫秒，整个采样窗平均 10.17 FPS。重启后在相同机位 [1640.5,199,1338.5]、偏航 180°、俯角 43°、FOV 70 下再取 200 帧，中位数 16.648、p95 19.075、最大 26.187 毫秒，平均 60.06 FPS。重进未重现长帧，当前数据无法区分渲染、分块更新、内存或系统调度因素。施工和逐格核对通过不代表帧时间合格。

可在游戏关闭后独立核对场景摘要、事件顺序、物资种类与消耗、扫描结果以及故障坐标。使用自己运行时返回的任务编号替换下例编号。重进核对须同时提供原施工任务目录。此工具检查本地记录的一致性，无法证明被一同篡改的整套记录可信。

```powershell
python -B scenarios/qz/audit.py "$srv/mtb/runs/qzlive01.T02-shortage"
python -B scenarios/qz/audit.py "$srv/mtb/runs/qzset1.T00-build"
python -B scenarios/qz/audit.py "$srv/mtb/runs/qzread03.T00-read" --fixtures $fixtures
python -B scenarios/qz/audit.py "$srv/mtb/runs/$reloadTask" --built "$srv/mtb/runs/qzlive01.T01-build"
python -B scenarios/qz/report.py --root "$srv/mtb" --run-id qzset1 qzset2 --markdown
```

`report.py` 只统计正式 `-build` 任务，默认输出 JSON，其中含每张卡的分批、耗时、性能、模组和代码版本。可追加 `--cards T00 T03` 限制核对集合，或加 `--additional-root <另一个本地 mtb 证据根>` 读取多份隔离实例报告。每张卡只能选择一次正式施工，出现重复时明确指定某一轮。没有完成或证据不全的卡不会计入通过总数，程序返回非零退出码。

## 能力边界与卸载

- 专服正式操作要求已登录的 `real_client`。只创建 EntityPlayerMP 或 FakePlayer 无法验证 Qz 登录、上传、持久身份或投影。服务端角色仍可执行 `qz.read`。Qz 关闭或适配器缺失时，通用场景独立运行。
- 实机适配器只注册在 beta3 宿主。只接受原版单物品、可无损往返的简单方块与保留格。拒绝实体、附件、复合方块实体和非平凡安装语义。场景要求消耗明细完整，最多 32 种材料。GTNH 工业扩展的真实机器、盖板、库存、流体和电量需要业务专项实测。
- `maxChunks` 应覆盖施工区外两圈照明邻区。Qz 自身对票据、上传、作业及快照另有限额。审批后中断的请求可能已产生部分效果。适配器通过 stopRestore 请求 Qz 停止作业，取消本身无法回滚。断联、异常重启或无回执时保留副本，重新扫描后再决定是否补料。
- 逐槽装填同一时刻只有一个未决槽位。每次收到数量一致且库存版本递增的回执才开始下一个槽位，整批结束后再与专服发料明细逐项比对。断联可能使当前槽位已扣料却没有收到回执。已确认的前几槽也可能已转入 Qz。禁止直接重发补料或换任务再次发料，应保留世界与报告、核对同一测试角色和实例的实际库存，不能确认时使用整套停机前测试快照重做。单任务至多 512 步、72,000 tick、3,600 秒、4,194,304 格及 256 个不同区块，超限或断线不作通过判定。
- 卸载时先停服并归档独立副本。移除两端的 mtb_qz 即可停用适配器。若同时移除 Qz 及相关依赖，使用装入 Qz 之前的无 Qz 测试副本。不要删除工作中的联调证据，不要移除整合包其他模组依赖的 UniMixins。
