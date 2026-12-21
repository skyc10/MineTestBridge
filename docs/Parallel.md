# 并行开发与分批验证

第二版交付基线为 `3e14f5a88a6b`。本页对应[路线图](ROADMAP.md)下一阶段。新增命令仅适用于含这些工具的后续提交。旧包继续用[第二版复测单](tests/0.2.1-修订复测.md)。

## 何时上实机

先集中写完能离线验证的逻辑。协议、边界、计算、回执解析、报告和场景生成随改随测。每条依赖游戏行为的功能先打通一个最小用例，再决定是否铺开同类功能。例如箱子 GUI 的开窗、读槽、点击、服务端库存核对要先在目标端验证。一个槽位的语义不成立时，先保留原始回执，暂缓依赖它的批量测试。

第一版 27 个批次的 218 次任务累计 2,633.178 秒，仅 A09 和 C01 的原生与 Qz 四次主建造就占约 77%。这个统计不含排队、启动和登录。把巨构放到最后，先用小样本拦截材料槽位、坐标、版本等错误。GTNH 双端另外记录从启动到两端就绪的耗时，优先减少重复登录。

| 时机 | 开发树 | 已冻结的候选 N | 失败处理 |
| --- | --- | --- | --- |
| 日常修改 | 主集成者固定契约，各组独占文件，附局部单测 | 无需每个提交排云端 | 契约不一致先修复再集成 |
| 功能链闭合 | 开始 N+1，保留 N 的提交号与输入清单 | 独立工作树构建一次，离线最多四路 | 构建、协议或来源不符，整包不进实机 |
| 目标接口验证 | 继续其他模块和离线审计 | 先空 Forge 短测，再做对应 GTNH、GUI 或双端专项 | 专项失败暂停其依赖项，其余可继续 |
| 候选稳定 | 修复另开提交，旧报告只读 | 同包执行完整离线验证、冷恢复、19 卡、长测等适用矩阵 | 分开记录失败、阻塞、未跑及未决 |

## 本轮分工和依赖

- 主集成者维护场景顺序、云端短测、审计预期和发布边界。只有指定操作者在授权范围运行游戏。
- 选测组维护[路径规则](Impact.md)与检查器。诊断组从单任务归档提取[首差和未决动作](Diagnostics.md)。展示组将审计索引转为[离线页面](Dashboard.md)。三组共享已约定的格式，互不等待游戏启动。
- 下一批可并行准备逐刻记录、GUI 槽位对照和工业物料守恒用例。先有原速记录才评估加速。先有独立预期才把观察升为验收断言。

## 固定一次验证

在开发树先运行 `python -B tools/impact.py --since 3e14f5a88a6b` 查看范围。提交后从本地可信提交创建空的独立工作树，下面的 PowerShell 示例每次使用新目录。只复制经检查的本机依赖与样本，不带走个人配置、存档、旧产物和运行目录。使用独立的 MCP 验证解释器，按[构建说明](Build.md)准备。

```powershell
$rev = git rev-parse --verify HEAD
$tree = "build/verify-" + $rev.Substring(0,12)
git worktree add --detach $tree $rev
if ($LASTEXITCODE -ne 0) { throw "请为本次验证选择新目录" }
foreach ($inputPath in ".local/deps",".local/gt/deps",".local/qz","private/MTB-v1/fixtures","private/MTB-v1/check_inputs.py") {
    $target = Join-Path $tree $inputPath
    New-Item -ItemType Directory -Force (Split-Path $target) | Out-Null
    Copy-Item -LiteralPath $inputPath -Destination $target -Recurse -ErrorAction Stop
}
Push-Location $tree
try {
    python -B tools/check.py --jobs 4 --with-fixtures --mcp-python $McpPython --out build/full.json
    if ($LASTEXITCODE -ne 0) { throw "离线检查失败" }
    git status --short
} finally { Pop-Location }
```

`$McpPython` 为已安装官方 MCP SDK 的解释器绝对路径。日常可加 `--since <上次已验证提交>`。发布前去掉该参数，核对六个 JAR 的 `sourceCommit`、`sourceDirty=false`、哈希和跳过项。成包后按最终包重新核对，开发树结果不能移给其他包。开始下一批开发时不要再修改验证树和其输入。

## 云端排队

新候选经过发布核验、获准实测后，沿用[任务单](tests/Gemini-复测任务.md)的初始化函数和已安装 wheel 的解释器。仅运行下列短测或旧版等效命令之一。

```bash
initialize_server "$W/quick" forge 25835
run_lab "$W/quick" "$J8" quick --preset quick --installed "$VP"
python3 -B tools/audit_lab.py --work "$W" --release RELEASE.json --expect quick --out "$R/quick-batches"
python3 -B tools/dashboard.py --index "$R/quick-batches/index.json" --out "$R/quick.html"
```

一次获取共享锁，一次启动。官方 MCP 自带 acceptance 和故障检查。随后依次检查箱子重载、物品守恒、双角色交换和小蓝图。短测一的断言数、负例和退出条件仍按原复测单核对。预设在锁内检查未使用的可写 Forge 实例。不支持混合自定义任务、客户端和恢复。预检拒绝也需保留操作者日志。

- CT 112 一次只跑一项共享锁下的重任务，双客户端属于同一项。先按实际资源预检。开发、离线审计和报告生成可与它重叠。
- 合批前核对提交、JAR、脚本、策略、白名单和种子。坐标、库存、角色和全局状态须无冲突。冷恢复、未安装、权限边界、独立计时、不同渲染配置和崩溃测试单列。池化前须证明独立冷场与两轮交换顺序的结果一致。
- 尚未启动的旧候选可标记为已替代并保留原因。在途任务不自动取消。未决写入禁止自动重放。第一版 A09 仅供调查。
- 比较相同用例和环境，分列排队、启动、登录、执行和停机时间，报告中位数、范围和失败次数。缺失阶段保留未知。调度优先级、预热池和游戏加速仍属规划，当前未测得云端提速比例。
