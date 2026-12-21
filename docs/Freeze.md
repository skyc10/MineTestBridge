# 本地冻结验证

在已有依赖的开发树内启动一次验证。只运行自己已审阅且可信的本地提交。验证器会执行指定提交中的 Python、Java 构建和测试代码，启用样本时还会执行固定摘要的交接检查脚本。请先按[构建说明](Build.md)准备本地输入。

单次验证可和开发并行。先提交候选，再在开发树继续写下一批代码，保持验证树与其输入不变。PowerShell 中的 `$McpPython` 应为装有官方 MCP SDK 的可信解释器绝对路径。

```powershell
$rev = git rev-parse --verify HEAD
python -B tools/freeze.py --commit $rev --jobs 4 --with-fixtures --mcp-python $McpPython
```

日常开发可缩小范围。`$base` 指上次已验证提交，先确认候选提交已包含支持 `--since` 的检查器。示例选用前一提交作为基准。

```powershell
$base = git rev-parse --verify HEAD~1
python -B tools/freeze.py --commit $rev --since $base --jobs 2
```

- 两个提交参数只接收本地唯一的 12 到 40 位十六进制提交 SHA。开发树中的暂存、未暂存和未跟踪文件不会进入候选源码。工作树固定在 `build/verify-<提交前12位>-<随机后缀>/`，启动时打印相对目录。每次新建并保留。
- 始终使用候选树中的 `tools/check.py` 重新构建，默认四路离线验证，可指定 1 至 4 路。增量规则见[范围选择](Impact.md)。启用样本和 MCP 只影响对应的可选范围。工具不启动游戏、不申请云端锁。
- 复制范围限于候选依赖锁定的基础构建文件、GT 编译依赖、Qz 编译依赖。启用 `--with-fixtures` 后增加历史读取器、MTB-v1 固定摘要的检查脚本、样本清单及清单列出的文件。此时若本机已有完整锁定的 Qz 可选依赖缓存，另带上原始归档和对应组件供 `tests/qz/test_deps.py` 验证。缓存不全时该测试可能跳过。不会复制整个缓存目录、个人配置、世界或旧 JAR 产物。
- 输入逐文件校验 SHA-256，拒绝链接、重解析点、多硬链接及特殊文件，检查结束后再次核对。依赖缺失、锁不符或候选工作树在验证中留下源码改动时应查明原因，另开新一轮验证。

## 查看记录

在打印的验证目录中查看 `build/freeze.json` 和 `build/check.json`。前者记录候选与基准、输入摘要、阶段、检查报告摘要和六个实物 JAR 的 SHA-256，后者记录测试阶段、选择范围、耗时和跳过项。验证器复核六个 JAR 的内部元数据、版本、提交号、`sourceDirty=false` 及与检查报告的一致性。准备阶段失败可能没有检查报告，工作树尚未建成时只保留终端错误。

PASS 仅覆盖已执行的离线检查。发布前去掉 `--since`，启用两项可选检查，审阅 `selection.missing`、`skips` 和产物来源，再按[并行计划](Parallel.md)安排实机验收。私有样本和本地验证树留在本机，提交记录前先脱敏。

## 开发包实机回执

在开发树使用 `tools/audit_lab.py --frozen` 指向原验证树根目录。工具会重新核对离线报告摘要、六个 JAR、源码提交和每个游戏实例实际加载的摘要。保留该树的 `build/check.json`、`build/freeze.json` 和 `dist`。只有来源一致的实例放在同一工作目录内。

```powershell
python -B tools/audit_lab.py --work $Labs --frozen $Tree --expect quick02 glass02 cold02 --out build/closed-round
python -B tools/dashboard.py --index build/closed-round/index.json --out build/closed-round/summary.html
```

`--release` 和 `--frozen` 互斥。发行包仍用原始 RELEASE.json。开发版的 `frozenScope` 只指明离线选择范围，不能证明所有实机任务已执行。报告和 JAR 的本地一致性校验也无法替代可信的代码来源。
