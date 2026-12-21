# Forge 冷源与独立副本

适用于 Forge 1.7.10 的服务端小场景。先单独启动一次无模组的空白专服，生成初始区块并正常停服。核对展开的文件后为这个实例建立摘要清单。每轮从同一份冷源复制，省去重复校验整份压缩包、解压和首次生成区块的工作。每轮仍需启动 JVM。实际节省时间需分开测量首次建源与后续复制、启动、运行、停服。

**限制** 仅支持可信的专用空白源。GTNH、玩家联机、机器存档、历史任务、身份恢复和区块票迁移均不支持。GTNH 的配置、队伍及模组额外数据仍需单独审计。需要真实存档恢复时继续走 `instance.py snapshot`。需要全新世界的用例和 `--quick` 仍走 `instance.py init`。

## 建立一次冷源

仅由已接受 [Minecraft EULA](https://aka.ms/MinecraftEULA) 且获准运行游戏的操作者执行。在受控实例目录新建同级源、清单和副本，使用独占的非特权回环端口。以下为本地 PowerShell 示例，`$Pack` 为原始 GTNH 2.9.3 Java 17–26 专服 ZIP，`$Java8` 为 Forge 用 Java 8 可执行文件，`$MainJar` 为待验主包。云端必须沿用[云端重任务锁](Cloud.md)，不直接在共享环境绕过锁启动以下游戏命令。

```powershell
python -B tools/instance.py init runtime/cold/src --profile forge --pack $Pack --port 25770 --eula-accepted
python -B tools/instance.py serve runtime/cold/src --java $Java8 --probe uninstalled --probe-samples 1
python -B tools/cold.py seal runtime/cold/src --pack $Pack --out runtime/cold/seal.json
```

逐条确认退出码为 0。空载探针会采样后自动保存停服。仅接受未开启写入、只启动过一次、无模组和无玩家的探针。检查 `clean=true` 和 `exitCode=0`。将 `seal` 输出中 64 位 `sha256` 存入独立可信记录，后续作为 `$TrustedSha`。已封存的源不可再启动、部署或修改。工具仅临时占用源的 `supervisor/owner.lock`，该目录须可写。

## 每轮新建副本

```powershell
python -B tools/cold.py clone runtime/cold/src runtime/cold/a --seal runtime/cold/seal.json --sha256 $TrustedSha --port 25771 --eula-accepted --allow-writes
python -B tools/instance.py deploy runtime/cold/a $MainJar
python -B tools/lab.py --server runtime/cold/a --java $Java8 --run-id cold-a --writes --case scenarios/actors/box-reload.json,PASS
```

下一轮改为新的目录、端口和运行号。仅需只读探索时省略 `--allow-writes` 和启动参数 `--writes`。只开放 `server_actor` 角色 alice、bob 和只读 observer。写入模式仅放行石头、箱子和彩色玻璃。其他材料或额外权限请用专用新实例。端口检查仅尝试回环绑定，不保留端口，启服时由运行器再检。

## 验证边界

- 建源核验官方包摘要，并逐一比对 Forge 启动文件、Minecraft 服务端及全部 libraries。复制前核对外部清单摘要、源身份、策略、停服记录、进程和锁、空白探针、名单、队列及库和世界文件。输入使用直接路径，拒绝链接和多硬链接。不要让其他进程写入源、副本和它们的父目录。
- 世界仅携带 level.dat、区域和村庄数据。拒绝玩家文件、非空区块票和未知世界文件。只允许 Forge 1614 写出的 22 字节空 TicketList，并排除该文件。核验测试种子及专服存档特征。这里依赖操作者已核定的空白探针来源，未解析所有区块实体或证明世界语义完全相同。
- 使用独立文件复制。复制后再次核对源及目标文件清单。重新分配身份、空名单、服务器配置、策略和交换目录。日志、家庭目录、存档锁、旧备份、玩家与缓存不会进入副本。成功后发布实例标记，在副本的 `supervisor/cold.json` 留存摘要、数量、复制字节数、端口检查与用时。中断后保留未完成目录，另选新名称重试，禁止在半成品上启动或覆盖。
- `serverStarted=false` 仅说明建源清单或复制命令未启动游戏。采集实机结论时，应以同包新实例执行相同用例，独立核对服务端断言、库存、事件和退出结果。用两个副本验证写入互不影响，再根据任务目标选择复用范围。
