# 增量离线检查

在独立 Git 工作树开发时，可按改动范围缩小离线单元测试集。先固定上次已验证的本地提交。下面的 `HEAD` 适合只验证本地未提交改动。若分支上已有新提交，请将两条命令里的 `HEAD` 换为分支起点或已验证提交的 SHA。

```powershell
python -B tools/impact.py --since HEAD
python -B tools/check.py --since HEAD --jobs 4 --out build/check-incremental-001.json
```

第一条只读 Git 并输出 JSON，第二条构建一次并运行选定检查。每次使用新的报告文件名。已有同一源码的完整 JAR 时可加 `--reuse`，旧 JAR 会被拒绝。修改构建规则、依赖或资源后应正常重建。请在运行期间保持该工作树和产物稳定，在其他工作树继续开发。

## 选择规则

- 合并基准到 HEAD 的差异、暂存区、未暂存和未跟踪且未忽略的文件。重命名纳入两端，删除纳入原路径。Git 读取失败时终止，修复基准或去掉 `--since` 运行全套已启用检查。
- 始终检查 JDK、公共契约、API、所有 JAR、全部静态场景和 core。仅改文档或无变化时也保留这些检查。
- 按 `tools/impact.py` 中的规则追加相关测试。举例来说，GT 客户端变更会选中 gt、client 和 python。共享代码和未识别路径触发全部单元。规则是人工维护的，新增跨模块依赖时应同步更新规则及测试。
- 计划只看本地 Git 路径。私有样本、忽略文件和本机依赖的变化需要主动执行完整检查。

## 如何阅读报告

`scope=offline-since` 表示按改动选择，`offline-all` 表示未使用增量选择。报告里的 `selection` 包含以下信息。

| 字段 | 含义 |
|---|---|
| baseCommit、headCommit、pathCount | 增量模式的基准、当前提交及变更路径数 |
| units、reasons、full | 计划单元、选择依据及是否选中全部单元 |
| enabled、notSelected | 计划中启用的单元、计划未选中的单元 |
| disabled、missing | 未启用的可选单元、被选中但未启用的单元 |

`full` 只描述选择范围。实际执行记录在 `tests`，PASS 仅覆盖本次启用且选中的离线范围。MCP 需要 `--mcp-python` 指向安装官方 SDK 的解释器，交接卡片需要 `--with-fixtures` 和本地样本、Qz beta2 / beta3。两项参数只启用相应单元，增量模式仍按改动选取。

发布前去掉 `--since`，启用两项可选检查，核对缺项和跳过项，再对固定提交安排隔离实机测试。离线报告始终标注 `liveVerification=NOT_RUN`。
