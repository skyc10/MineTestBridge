# 同机云端实测

客户端和专服可全部运行在同一台已授权的 Linux x86_64 主机上。日常 Windows 端无需启动游戏。SDK 和 MCP 读写云端专服的私有 `mtb/` 目录。运行器不登录 SSH，不新建公开服务。桌面端使用已有受控任务通道，或在云端有授权的同机环境运行 stdio MCP。不要把 Linux 路径当作本地 Windows 的 `MTB_ROOT`。

## 运行组合

| 场景 | 选择 | 证据 |
| --- | --- | --- |
| 通用逻辑 | `--preset server`，无客户端 | 专服箱子、角色、负例、复现和 SDK。可叠加 `--check-mcp` |
| GUI、外观、Qz | `--game` 开一端。箱子取证选 `--preset visual --allow-actions --allow-capture` | 原生回环连接，GTNH 先找空热键槽。图片只作取证 |
| 两人同箱 | 初始化 `--clients 2` 并配对，`--preset duo --game A --peer-game B --allow-actions` | 同服两个独立 JVM，分别确认玩家、窗口、观察与库存，拒绝截图 |
| 自选任务 | `--case FILE[,VERDICT[,CODE]]` 可重复，或限时 `--session-seconds 600` | 一个批次完成后保存并停止。任务超时不得更换 ID 重发 |

[完整可复制命令](tests/Gemini-复测任务.md) 已列出创建、配对、运行和复核方法。`tools/cloud.py` 只适合已有共享调度锁的非特权 Linux 账户。`tools/lab.py` 可单独用于已有调度环境。两种入口均使用同一个 `tools/instance.py`。CT 112 复用已有 `/srv/biotech/runner/ci.lock`，不得嵌套加同一把锁。游戏目录私有，默认写关闭，只允许 `MTB_Test`、回环与独立身份。登录是离线测试白名单，不能代替官方账号或跨机网络验收。

## 核显与资源

- 以测试账户确认 `/dev/dri/renderD128` 可读写。只读到 DRM 版本或看到 Xvfb 不足以判断 GPU。CT 112 的实测路径为 Xvfb 禁 TCP + VirtualGL 3.1.5 的 `vglrun -d egl0 -c proxy`。用 `--vglrun` 和 `--renderer 'UHD Graphics P630'` 要求游戏内渲染器吻合。单用 Xvfb 可能走 llvmpipe，软件样本另列。
- 已有 Forge Java 8 和 GTNH Java 21 的 P630 记录。默认 1024×640、视距 4、上限 60 FPS。GTNH 两客户端加专服的堆上限合计接近 16 GiB，另有堆外与显存共享开销。按任务分配 0、1 或 2 个客户端，先看当前余量，不并发跑多个重任务。`lab.json` 的进程 RSS 峰值包括共享页面，各自峰值不能相加当作同刻内存占用。
- 每台客户端用各自独立的资源、home、临时目录、配置和测试名。GTNH 2.9.3 的 Forge 1614 快速回环登录先初始化 Forge 登录闩锁，再用 GuiConnecting 完成正常本地握手。只允许在入服前的已知握手竞争上重试，场景动作不自动重做。

## 交互调试

在已初始化、停机且未占用的专服上启动下列受控窗口。另一个同机终端设置 `MTB_ROOT="$S/mtb"` 后使用安装版 SDK、CLI 或 [Codex MCP](SDK.md)。按 `interactive` 回执获取本次会话，先查状态。用完可提前创建该批次的 `supervisor/lab-debug01/finish` 空标记。到期时运行器请求取消当前任务并正常停服。不要在临近到期时提交长任务。

```bash
python3 -B tools/cloud.py --lock "$LOCK" --server "$S" --java "$J8" --run-id debug01 --session-seconds 600
```

示例为只读模式。写操作另需初始化 `--allow-writes` 与启动 `--writes`。完成后核查 `last-stop.json`、`lab.json`、请求终态与残留的未知副作用。设备不可用、白名单不匹配、用户目录冲突或共享锁等待超时均应明确阻塞。
