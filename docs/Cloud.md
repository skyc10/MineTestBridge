# 同机云端实测

客户端和专服可全部运行在同一台已授权的 Linux x86_64 主机上。日常 Windows 端无需启动游戏。SDK 和 MCP 读写云端专服的私有 `mtb/` 目录。运行器不登录 SSH，不新建公开服务。桌面端使用已有受控任务通道，或在云端有授权的同机环境运行 stdio MCP。不要把 Linux 路径当作本地 Windows 的 `MTB_ROOT`。

## 运行组合

| 场景 | 选择 | 证据 |
| --- | --- | --- |
| 最小回归 | `--preset quick --writes`，仅全新 Forge，发布验收加 `--installed "$VP"` | [一次启动](Parallel.md)检查 MCP、箱子、守恒、交换和小蓝图。尚待云端验证 |
| 通用逻辑 | `--preset server`，无客户端 | 专服箱子、角色、负例、复现和 SDK。可叠加 `--check-mcp` |
| GUI、外观、Qz | `--game` 开一端。箱子取证选 `--preset visual --allow-actions --allow-capture` | 原生回环连接，GTNH 先找空热键槽。图片只作取证 |
| 单人同服重连 | 独立新世界，`--game A --writes --allow-actions --reconnect`，不混用其他预设或截图 | 保持专服、世界会话和隔离身份，确认原连接退出，再启动新客户端读取原箱 |
| 两人同箱 | 初始化 `--clients 2` 并配对，`--preset duo --game A --peer-game B --allow-actions` | 同服两个独立 JVM，分别确认玩家、窗口、观察与库存，拒绝截图 |
| 自选任务 | `--case FILE[,VERDICT[,CODE]]` 可重复，或限时 `--session-seconds 600` | 一个批次完成后保存并停止。任务超时不得更换 ID 重发 |

[完整可复制命令](tests/Gemini-复测任务.md) 已列出创建、配对、运行和复核方法。`tools/cloud.py` 只适合已有共享调度锁的非特权 Linux 账户。`tools/lab.py` 可单独用于已有调度环境。两种入口均使用同一个 `tools/instance.py`。CT 112 复用已有 `/srv/biotech/runner/ci.lock`，不得嵌套加同一把锁。游戏目录私有，默认写关闭，只允许 `MTB_Test`、回环与独立身份。登录是离线测试白名单，不能代替官方账号或跨机网络验收。

## 核显与资源

- 以测试账户确认 `/dev/dri/renderD128` 可读写。只读到 DRM 版本或看到 Xvfb 不足以判断 GPU。CT 112 的实测路径为 Xvfb 禁 TCP + VirtualGL 3.1.5 的 `vglrun -d egl0 -c proxy`。用 `--vglrun` 和 `--renderer 'UHD Graphics P630'` 要求游戏内渲染器吻合。单用 Xvfb 可能走 llvmpipe，软件样本另列。
- 已有 Forge Java 8 和 GTNH Java 21 的 P630 记录。默认 1024×640、视距 4、上限 60 FPS。GTNH 两客户端加专服的堆上限合计接近 16 GiB，另有堆外与显存共享开销。按任务分配 0、1 或 2 个客户端，先看当前余量，不并发跑多个重任务。`lab.json` 的进程 RSS 峰值包括共享页面，各自峰值不能相加当作同刻内存占用。
- 每台客户端用各自独立的资源、home、临时目录、配置和测试名。GTNH 2.9.3 的 Forge 1614 快速回环登录先初始化 Forge 登录闩锁，再用 GuiConnecting 完成正常本地握手。只允许在入服前的已知握手竞争上重试，场景动作不自动重做。

### 启动前估算

在云端以实际测试账户运行。下列命令只读取 Linux 可见计数，不分配内存、申请调度锁或启动 JVM。

```bash
python3 -B tools/memory_plan.py --profile forge --clients 0
python3 -B tools/memory_plan.py --profile gtnh --clients 1
python3 -B tools/memory_plan.py --profile gtnh --clients 2
```

| 配置 | 专服上限 MiB | 每端上限 MiB | 一端合计 MiB | 双端合计 MiB |
| --- | ---: | ---: | ---: | ---: |
| Forge | 1,536 | 2,048 | 3,584 | 5,632 |
| GTNH | 5,900 | 5,120 | 11,020 | 16,140 |

`measurement.available` 取可见 `MemAvailable` 与当前 cgroup v2 及其可见父级 `memory.max - memory.current` 的最小值，不加交换空间，不预扣可回收缓存。可见有限上限无法读取用量时返回 `UNKNOWN`。没有内存计数的平台也返回 `UNKNOWN`。这次读取受容器命名空间限制，不能说明宿主一定有余量。堆上限既不含堆外、图形与系统开销，也不代表实际常驻量。

`FITS` 表示当时可见余量达到堆上限总和及指定预留，`SHORTFALL` 表示不足。默认只提示。给 `memory_plan.py`、`cloud.py` 或 `lab.py` 显式传 `--reserve-mib 1536` 后，只有 `FITS` 才继续。1536 是示例预留，须结合实际负载调整。估算工具拒绝时退出 3。运行器拿到共享锁后再测，拒绝时在 `supervisor/lab-<运行号>/lab.json` 留下 `memoryPlan`、`blocked` 和 `serverStarted=false`，不会启动 JVM、创建客户端锁或请求停服。重新排队要用新批次号。缺少内存时先做专服和单端，双端保留未测并说明原因。

`--server-heap-mib` 与 `--client-heap-mib` 分别调整专服及每个客户端的最大堆，单位是整数 MiB。默认值如表。不能给纯专服任务指定客户端堆。更改堆上限后需单独验证启动、GC、帧时、峰值及退出。不要为通过预检盲目调小。配对任务还会逐端核对 `mtb_client`、`mtb_qz`、`mtb_gtclient` 的名称与 SHA-256。保留原始发行文件名，专服独有的主包、GT 和 sample 不放进客户端。`lab.json` 分别保存 `artifacts` 和 `clientArtifacts`。真实重登取证见 [客户端检查](Client.md)。

### 成品、端口与 MCP 预检

`lab.py` 在启动器之前核对本版本的主包和各个已安装 MTB 组件。解压包运行时还校验 `RELEASE.json` 的版本和组件摘要，READY 后再比对主包实际版本、提交及干净构建标志。专用的无模组对照仍从 `instance.py serve --probe uninstalled` 执行。第三方测试插件须自验来源。

`cloud.py`、`lab.py`、`instance.py serve` 接受 `--port-wait 0..120`，默认 75 秒，传 `0` 只检查一次。运行器仅尝试绑定实例已配置的 `127.0.0.1` 端口并立即释放。只有 `EADDRINUSE` 会等待，约每秒一次。此错误可能来自仍在使用的端口或连接关闭后的短时占用，不能据此断定 `TIME_WAIT`。不会监听、连接、启用地址复用、换端口或停止占用方。`--lock-wait` 单独限制调度排队时间。拿到调度锁后，等待端口或检查 MCP 的耗时也计入本次占用，运行器会在启动前复查内存。

叠加 `--check-mcp` 时，即使同批次先执行专服套件，也会在等待端口、创建客户端锁和调用专服启动器之前检查两侧 Python 环境。每侧限时 15 秒，预检只核对导入、所用接口和版本，不安装依赖。真实握手、工具调用与实机断言另看 `mcp.json`。

1. 外层运行 `cloud.py` 或 `lab.py` 的解释器需能导入官方 `mcp` 客户端。使用复测单的私有离线依赖时，确认 `$M` 指向准备好的测试根，每次新开终端重新执行 `export PYTHONPATH="$M/deps/mcp-validation"`。也可在已安装客户端的环境运行。`1.30.0` 为本轮验证版本，其他版本通过接口检查后保留 `MCP_SDK_NOT_REFERENCE` 提示并继续。
2. `--installed "$VP"` 指定内层 MCP 服务端解释器。它用 `-IB` 隔离导入，必须已装同版 `minetestbridge` 与 `minetestbridge-mcp` 两个 wheel，外层 `PYTHONPATH` 不能替代安装。省略 `--installed` 时从项目源码加载。两种模式都核对 SDK 和服务端版本是否与 `tools/build.py` 一致。

查看 `supervisor/lab-<运行号>/lab.json` 定位未启动原因。

| 字段 | 含义 |
| --- | --- |
| `jarPreflight` | `MTB_JAR_SET` 表示缺少本版主包或混入其他版本，`MTB_RELEASE_INVALID` 表示发行记录无效，`MTB_JAR_MISMATCH` 表示已装组件摘要不符 |
| `phaseMs` | 进程内单调计时。仅列实际进入的预检、启动、专服套件、MCP、GT、登录、场景、重连、交互和清理阶段。共享锁排队、Xvfb 准备和解包另计 |
| `mcpPreflight` | `READY` 或 `BLOCKED`，保留客户端、MTB 运行时及包版本。缺少依赖或接口看 `MCP_CLIENT_UNAVAILABLE`、`MCP_SERVER_UNAVAILABLE`，超时看对应的 `TIMEOUT`，MTB 版本冲突为 `MCP_SERVER_VERSION` |
| `portCheck` | 回环地址、端口、等待预算 `waitSeconds`、尝试次数 `attempts`、实际耗时 `waitMs`。超时为 `PORT_BUSY`，其他绑定失败为 `PORT_BIND_FAILED`，失败保留系统错误号 |
| `launcherStarted` / `launcherExit` | 是否成功创建 Python 启动器及其退出码。启动器在实例独占锁内只再做一次零等待绑定检查，竞争失败记 `portRecheck`，其他启动器失败记 `LAUNCHER_FAILED` |
| `serverStarted` / `serverExit` | 仅当实例、`launchId` 和启动器 PID 与本次 JVM 回执一致才确认启动。`serverExit` 来自该 JVM 的停服回执。启服就绪还要看新 `worldSession`。`clean` 需要本次正常停服证据 |

预检拒绝会记录 `blocked` 和 `error`，`tasks` 为空、`matched=false`，不沿用旧停服结论。确认未启动后，先处理阻塞再用新批次号排队。若已启动、回执丢失或副作用未知，先对账进程、日志和任务终态。更换批次号不会清理场地，禁止自动重放可能已执行的操作。

### 停服后核对批次

在已验证的发行包根运行以下命令。`$W` 指向私有工作根，专服目录位于其下一层或两层。将示例运行号替换为本次应执行的完整清单，输出目录须为新目录。

```bash
python3 -B tools/audit_lab.py --work "$W" --release RELEASE.json --out "$W/batch-review" \
    --expect base restored pairgt1 pairgt2
```

`index.json` 保存逐批结果，`index.md` 摘录运行号、状态、退出码、预检数值、已知阻塞码及任务首错步骤和坐标，不复制原始错误消息、路径或进程日志。两份文件都留在私有目录。退出码 `0` 对应 `CONSISTENT`，仅说明所列来源和回执一致。预期负例仍保留 `FAIL`、`BLOCKED` 或 `UNSUPPORTED`，只读观察保留 `OBSERVED`。审计不重跑断言，也不代替图像、性能和业务验收。任何缺口或矛盾都需复核，总状态为 `REVIEW`，退出码 `1`。

- 缺少预期批次标为 `NOT_RUN`。`serverStarted=false` 且无相反证据才标 `NOT_STARTED`。先查 `blocked`、`portCheck`、`portRecheck` 和 `mcpPreflight`。启动器零等待复检失败可以有 `launcherExit`，但若还出现 JVM 退出码、世界会话、停服结果、实际任务或矛盾的检查记录，则标为 `REVIEW`。旧格式保留原有进程字段的证据边界，不推断新的启动器回执。
- 专服套件、MCP 和各个 GT 阶段分别核对。`missingChecks` 列出缺失或不完整的检查。即使 MCP 中断，仍保留与本次世界及构建相符的套件任务。GT 只按 `gt` 与 `gtRuns` 共同确认的阶段取证，失败阶段内部可能已有写入，不猜测未记录的组号。检查器不扫描所有未引用的任务。
- `missing` 按计划顺序列出缺少直接回执的任务。`notReached` 仅列已核实前一任务未达预期并导致中断的后续任务。若 `parallel` 在 `sample` 出现 `NO_FRAME_OVERLAP`，计划中的 `parallel-race` 可以据此确认未进入。若 `parallel-race` 在 `dual` 出现 `CLIENT_DESYNC`，保留这条实际争抢任务的结论和坐标。单纯缺少回执不能判断动作是否发生，先按原任务号核对，禁止自动重发。

## 交互调试

在已初始化、停机且未占用的专服上启动下列受控窗口。另一个同机终端设置 `MTB_ROOT="$S/mtb"` 后使用安装版 SDK、CLI 或 [Codex MCP](SDK.md)。按 `interactive` 回执获取本次会话，先查状态。用完可提前创建该批次的 `supervisor/lab-debug01/finish` 空标记。到期时运行器请求取消当前任务并正常停服。不要在临近到期时提交长任务。

```bash
python3 -B tools/cloud.py --lock "$LOCK" --server "$S" --java "$J8" --run-id debug01 --session-seconds 600
```

示例为只读模式。写操作另需初始化 `--allow-writes` 与启动 `--writes`。完成后核查 `last-stop.json`、`lab.json`、请求终态与残留的未知副作用。设备不可用、白名单不匹配、用户目录冲突或共享锁等待超时均应明确阻塞。
