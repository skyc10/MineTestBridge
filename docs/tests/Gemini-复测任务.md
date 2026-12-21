# 给 Gemini 的 MineTestBridge 全量复测单

请按这份任务单独立复测 **codex/mtb-040 预览包**，交回一份中文 Markdown 总结和机器可读结果。仅在用户指定这份 0.4.0 ZIP 后开始。0.1.0 已暂停，0.2.0 未启动。每个版本独立存档。先读 [修订短测](0.4.0-修订复测.md) 和 [增量核查与结果模板](下一版-增量复测.md)。本版 `0.4.0`，协议 `1.0`。候选 ZIP 的 `RELEASE.json` 锁定源码提交，`SHA256SUMS` 锁定文件。不要拿旧 `gemini` 分支、旧 `smoke11` 或目录里同名的开发版 JAR 代替。每轮保留失败记录。遇到阻塞先归档，继续不依赖该项的组。

## 验收顺序

| 优先级 | 必须执行 | 交回证据 |
| --- | --- | --- |
| P0-1 | 输入、整包和离线回归 | 版本、SHA-256、逐项结果和跳过原因 |
| P0-2 | 空目录安装，纯 Forge、SDK、MCP、SPI、原生 T01/T02、B3/B5、冷恢复 | `lab.json`、`suite.json`、`mcp.json`、重放前后差异 |
| P0-3 | 只读、未安装、关闭、标记不符、缺适配器 | 四组 `idle.json`、正常停服、降级记录 |
| P0-4 | Qz 正式投影、施工、故障、移除和重进 | T01/T02、负例、UUID、坐标、校验和三阶段投影图 |
| P0-5 | GTNH 2.9.3 空载设备和重新读取 | GT5U 身份、8 刻时间线、重启前后读数 |
| P1 | Forge / GTNH 单端、截图、MCP 图像、双端争抢 | 真实窗口、两端回执、内存、帧时、异常频次和失败前缀 |
| P2 | 原生 19 张重读，Qz 19 张实机，优先补 C01 和 A09，性能与组合测试 | 逐卡报告，分开列出环节和未覆盖项 |

P0 是首包移交验收，P1、P2 也请执行并分别给结论。所有结果都要注明实际测试的版本。`PASS` 只用于独立断言通过的正例。被正确拒绝、预期故障复现可记为“符合预期”，保留原始 `BLOCKED / FAIL / UNSUPPORTED`。没有独立预期只记 `OBSERVED`。未执行写 `NOT_RUN`，未知副作用写 `INDETERMINATE`。不将其中任一情况换算成所有测试通过。

## 环境和授权

- Windows 只做读代码、校验、离线编译和取回报告。游戏全部在已授权的 CT 112 内以 `biotech` 账户运行，目录限 `~/mtb`。新建专用实例，不修改其他会话的工程、实例、存档、进程和锁。BioTech 开发及建模树只读。使用操作者已接受 EULA 的 MTB 隔离副本。
- 不改系统、PVE、显卡权限和个人配置，不启动公网或新的远程服务。只能走已有受控传输通道，不能把连接配置、令牌、私有卡片、世界、原始日志或截图提交到 Git。没有通道就交回具体阻塞，不能改用本地游戏。
- 云端重任务复用 `/srv/biotech/runner/ci.lock`。`tools/cloud.py` 自带 `flock`，不要外面再套一层。每次只排一个重任务，等正常退出再启动下一轮。锁等候超时按未启动处理，禁止抢锁或停止其他进程。双人测试为同一任务中的一台专服和两个客户端。CT 过去可见 16 GiB，GTNH 双端曾只余约 1.07 GiB。上一轮预检可见 14 GiB。每轮先用 `free -m` 复查，结合实际资源上限、单端峰值和堆外开销判断。若不足，记录资源阻塞，继续能安全执行的其他组。禁止同时跑两组 GTNH。
- 本次不改生产逻辑，不给测试玩家 OP，不改第三方静态字段或强制刷新库存，不以手工补料、写入订单或改变预期掩盖问题。需要改框架时另开缺陷，记录候选包与改动前后对照。真实业务 A1–A8 交给 [BioTech 会话](../BioTech联调.md)。
- 代码块按组使用。`set -euo pipefail` 会在命令失败时结束当前 Bash，分组执行，记录 SSH 退出码。重连后只恢复已建目录、变量和函数，确认本轮进程已停，再执行无依赖的下一个组。不要把全部命令拼成一个脚本，也不要给整个操作函数加 `|| true`，以免其中的失败被忽略。固定坐标的写入用例不能原地重跑。`--run-id` 更换只影响证据标识，不清空场地。

## P0-1 · Windows 离线复测

在 `D:\MineTestBridge\build\release030` 预览代码根目录打开 PowerShell 7。确认当前提交与候选包来源一致。下列 `--reuse` 检查当前成品，不覆盖它。要验证干净重建，在独立干净检出按 [构建说明](../Build.md) 操作。若发生来源漂移先核对候选包，不能把另一提交的构建记到本轮。

```powershell
$ErrorActionPreference = 'Stop'
$env:PYTHONUTF8 = '1'
$env:PYTHONPATH = 'sdk-python;mcp-server'
git status --short --branch
git rev-parse HEAD
$REV = (git rev-parse HEAD).Substring(0,12)
$Archive = "dist/MineTestBridge-0.4.0-next-$REV.zip"
Get-FileHash -Algorithm SHA256 -LiteralPath $Archive
python -B tools/release.py --verify $Archive
if ($LASTEXITCODE) { throw 'Unexpected release' }
$Audit = 'build/gemini-' + [guid]::NewGuid().ToString('N')
New-Item -ItemType Directory -Path $Audit | Out-Null
$McpPython = (Resolve-Path '../../tests/python/build/mcp-validation/Scripts/python.exe').Path
python -B private/MTB-v1/check_inputs.py --repo D:/BioTech-Dev --ref f9321bb279e2616a032500060c60f04a387d8107
if ($LASTEXITCODE) { throw 'Private input mismatch' }
python -B tools/check.py --with-fixtures --reuse --mcp-python $McpPython --out "$Audit/offline.json"
if ($LASTEXITCODE) { throw 'Inspect offline.json and stdout' }
python -B adapters/blueprint/run_matrix.py --all --out "$Audit/native-plan.json"
python -B scenarios/qz/suite.py --export "$Audit/qz-plan" --mode build --samples 40
git diff --check
```

核对 `offline.json` 各阶段退出码、`skips`、测试版本和全部 7 个 JAR。协议现有 83 动作、75 份静态场景、122 个跨语言向量。覆盖重复键、非法参数、动作白名单、越界、预算、幂等、取消、停刻、崩溃、落盘失败、事件顺序和重放。检查三项新点击字段、缺失字段拒绝、旧证据兼容、单端及双端审计、Java 8 字节码和 SRG 映射。Windows 符号链接用例可能跳过，Linux 需补跑。私有样本应有 19 张、370,102 个实体、T02 四向 500 个位置、beta2 和 beta3 各 5,899,164 格、141,579,936 次位置变换。原生计划仅 `NOT_RUN`。Qz 离线导出预期 19 卡 23 任务。若本机缺少指定 MCP 测试环境，单列缺项，用下方 CT 的独立官方 SDK 补验。

## P0-2 · CT 安装和专服

### 1. 私有目录和 wheel

把已核验的 `MineTestBridge-0.4.0-next-<提交前12位>.zip` 及同名 `.zip.sha256` 放在 `~/mtb/stage/next-<提交前12位>/`。若已暂存只需核验。请将 `REV` 设为本轮确切的 12 位提交号，禁止按“最新目录”猜测。复制以下命令到 CT 112 的授权 Bash 会话。包内为平铺目录。若本机没有 `unzip`，下文直接使用标准库。

```bash
set -euo pipefail
umask 077
test "$(id -un)" = biotech
cd "$HOME/mtb"
M="$PWD"
: "${REV:?先 export REV=预览提交前12位}"
[[ "$REV" =~ ^[0-9a-f]{12}$ ]]
STAGE="$M/stage/next-$REV"
ARCHIVE="MineTestBridge-0.4.0-next-$REV.zip"
(cd "$STAGE" && sha256sum -c "$ARCHIVE.sha256")
W="$(mktemp -d "$M/verify-$REV-XXXXXXXX")"
printf '本次证据根 %s\n' "$W"
mkdir "$W/package" "$W/results"
python3 -m zipfile -e "$STAGE/$ARCHIVE" "$W/package"
cd "$W/package"
sha256sum --quiet -c SHA256SUMS
python3 -B tools/release.py --verify "$STAGE/$ARCHIVE"
COMMIT="$(python3 -c 'import json; print(json.load(open("RELEASE.json"))["sourceCommit"])')"
[[ "$COMMIT" == "$REV"* ]]
python3 -c 'import json; x=json.load(open("RELEASE.json")); assert (x["version"],x["stage"])==("0.4.0","next-preview")'
export PYTHONUTF8=1 PYTHONDONTWRITEBYTECODE=1
export XDG_RUNTIME_DIR="$M/run" XDG_CACHE_HOME="$M/cache"
export PATH="$M/deps/x11/usr/bin:$PATH"
export LD_LIBRARY_PATH="$M/deps/vgl/usr/lib"
LOCK=/srv/biotech/runner/ci.lock
PACK="$M/deps/server.zip"
MC="$M/stage/cache01/mc"
FIX="$M/stage/v1-cards01/private/MTB-v1/fixtures"
QZ="$M/stage/qzlibs01/qz"
J8="$M/deps/jre8/bin/java"
J21=/usr/lib/jvm/java-21-openjdk-amd64/bin/java
VGL="$M/deps/vgl/opt/VirtualGL/bin/vglrun"
R="$W/results"
MAIN=dist/MineTestBridge-0.4.0.jar
SAMPLE=dist/mtb_sample-0.4.0.jar
CLIENT=dist/mtb_client-0.4.0.jar
GT=dist/mtb_gt-0.4.0.jar
GTUI=dist/mtb_gtclient-0.4.0.jar
QA=dist/mtb_qz-0.4.0.jar
test -r "$LOCK"
test -r "$FIX/index.json"
free -m
for n in 0 1 2; do
    memory_rc=0
    python3 -B tools/memory_plan.py --profile gtnh --clients "$n" --reserve-mib 1536 \
        > "$R/memory-$n.json" || memory_rc=$?
    [[ "$memory_rc" == 0 || "$memory_rc" == 3 ]] || exit "$memory_rc"
    cat "$R/memory-$n.json"
done
df -h "$W"
python3 -m venv --without-pip "$W/venv"
VP="$W/venv/bin/python"
PYTHONPATH="$M/deps/pip-25.3-py3-none-any.whl" "$VP" -m pip --disable-pip-version-check install --no-cache-dir --no-index --no-user --find-links wheels minetestbridge-mcp==0.4.0
"$VP" -IB -m mtb validate scenarios/acceptance.json
export PYTHONPATH="$M/deps/mcp-validation"
python3 -B tests/python/check_mcp_sdk.py --installed-python "$VP"
python3 -B -m unittest discover -s tests/ops -v
python3 -B -m unittest discover -s tests/python -v
```

`$VP` 只安装两个 wheel，官方 Python MCP SDK 1.30.0 由外层测试解释器使用。核对 MCP 2025-11-25 握手、九工具及原生 PNG。回执中区分离线传输和游戏实测。记录 `$W`，尤其是长任务前。中途新开 Bash 时只重新设置已有变量、函数、工作目录与环境，不能再次初始化、覆盖目录或重放不确定请求。

### 2. 全套共用函数

```bash
initialize_server() {
    local target="$1" profile="$2" port="$3"
    shift 3
    python3 -B tools/instance.py init "$target" --pack "$PACK" --profile "$profile" \
        --port "$port" --eula-accepted --allow-writes --jar "$MAIN" "$@"
}
run_lab() {
    local server="$1" java="$2" tag="$3"
    shift 3
    python3 -B tools/cloud.py --lock "$LOCK" --server "$server" --java "$java" \
        --writes --run-id "$tag" --reserve-mib 1536 "$@" 2>&1 | tee "$R/$tag.log"
}
prepare_client() {
    local folder="$1" profile="$2"
    shift 2
    local packargs=()
    if [[ "$profile" == gtnh ]]; then packargs=(--pack "$M/deps/client.zip"); fi
    python3 -B tests/client/pair.py prepare --platform linux --cache "$MC" --game "$folder" "${packargs[@]}"
    python3 -B tests/client/pair.py check --game "$folder"
    cp -- "$CLIENT" "$@" "$folder/mods/"
}
pair_roster() {
    python3 -B tests/client/pair.py pair --server "$1" --offline-test-user
}
run_view() {
    local server="$1" java="$2" tag="$3" game="$4"
    shift 4
    run_lab "$server" "$java" "$tag" --game "$game" --allow-actions \
        --vglrun "$VGL" --renderer 'UHD Graphics P630' "$@"
}
```

本轮示例预留 1,536 MiB，在共享锁内复算。若有明确的资源实测依据，可按 [云端说明](../Cloud.md) 调整并记录。严格检查因余量不足阻塞时，记录 memoryPlan 并继续其他组。不要直接去掉开关硬跑双端。这些函数只用于本次新目录。`prepare_client` 目标必须尚不存在，`pair_roster` 必须在首次启动前。端口仅为示例，遇占用改用新的空目录和未占用高端口。`run_lab` 负责加锁、选择 JVM、校验新会话、提交、保存和停服。每组必须检查 `supervisor/lab-<tag>/lab.json` 的 `matched`、`clean`、退出码和 `artifacts`，以及 `last-stop.json`。不要把管道中 `tee` 的成功当作游戏成功。

### 3. 无 GT、无 Qz 基线与业务几何

```bash
S="$W/server"
B="$W/bench"
python3 -B adapters/blueprint/biotech_inputs.py --fixtures "$FIX" --controller -800 72 -800 --facing west --out "$B"
initialize_server "$S" forge 25811 --jar "$SAMPLE"
run_lab "$S" "$J8" base --preset server --check-mcp --installed "$VP" \
    --case scenarios/sample/furnace.json \
    --case "$B/B3-south-preflight.json" --case "$B/B3-west-preflight.json" \
    --case "$B/B3-north-preflight.json" --case "$B/B3-east-preflight.json" \
    --case "$B/B5-build.json" --case "$B/B5-verify.json"
python3 -B tools/instance.py snapshot "$S" "$W/cold"
initialize_server "$W/restored" forge 25812 --restore "$W/cold" --jar "$SAMPLE"
run_lab "$W/restored" "$J8" restored --check-server --restore-from "$S/mtb" --original-id base \
    --case "$B/B5-verify.json"
```

| 核查项 | 必须看到的结果 |
| --- | --- |
| `suite.json` 的 32 项（含 SPI） | 箱子转移一次、角色放箱、卸载重读、同刻角色争抢、拒绝争抢、部分转移重连、团队清理、工具、FakePlayer、事件取消、蓝图变换和错误 metadata、NBT、移动和红石通过。发现为 OBSERVED。新加交换、数值守恒、立体通行和连续读数。20 个正例共 173 条断言、10 个预期 BLOCKED、1 个故意 FAIL、1 个 OBSERVED。无 SPI 时为 30 项，单列不支持的两项 |
| 正常执行中的拒绝 | `insufficient / obstructed / shortage / unloaded / unknown / timeout` 分别为 `INSUFFICIENT_ITEMS / NO_LINE_OF_SIGHT / MATERIAL_SHORTAGE / CHUNK_UNLOADED / UNKNOWN_BLOCK / CONDITION_TIMEOUT` |
| 守卫 | 七个直接投递的非法输入 `REJECTED`、零 INTENT，`untouched` 仍为空气。另七项角色守卫核对未创建、重连碰撞、区块边缘、够不到、双箱、未加载、移动碰撞，详见 `tests/actors/live_guards.py` |
| 故障与重放 | `base.negative` 在 [872,80,872] 实为 air，期望 diamond_block，保留 FAIL。`check-failure` 确认未写后续，`restored.reproduced` 在新世界会话同一位置同一差异，`sameDifference=true`。快照清单 SHA 与恢复环境的 `snapshot` 一致 |
| `mcp.json` | SDK 读取环境和完整提交，`base-mcp.all` 10 断言，故障坐标 [707,80,709]，箱子 [0,1]，同号重发只确认一次，冲突和重复取消正确。另查 exploration 中现场快照与 tile 观察、独立四项预期、已安装 MCP 版本。保存 `callsThroughResult` 和实际等待时间，逻辑零截图 |
| SPI、B3 与 B5 | 外部熔炉字段 4 断言，四向各 4 条净空断言。留空台 6,770 实体，125 格无方块和方块实体，建造 19、验证 14、恢复再验 14。此处未放业务机器 |

### 4. 原生 T01、T02 及全量矩阵

下面按原生矩阵生成受限 JSON，再交由统一端自动跑。先执行小件。P2 时执行其余 17 张，单独使用新实例和冷快照。使用 `prepare` 的稳定槽位，禁止把世界重写当作恢复验证。

```bash
native_group() {
    local group="$1" port="$2"
    local slices=()
    if [[ "$group" == benchfast ]]; then slices=(--blueprint-throughput); fi
    local native="$W/$group"
    mkdir "$native"
    PYTHONPATH=adapters/blueprint:sdk-python python3 - "$FIX" "$native" "$group" <<'PY'
from pathlib import Path
import sys
import run_matrix as matrix
from mtb import canonical
root, out, group = sys.argv[1:]
cards = {"native": matrix.ORDER[:2], "remaining": matrix.ORDER[2:],
         "benchstd": ("T00", "T07"), "benchfast": ("T00", "T07")}[group]
for verify, prefix in [(False,"build"), (True,"check")]:
    for row, scene in matrix.prepare(Path(root),cards,[960,24,960],group,verify=verify):
        with (Path(out)/f"{prefix}-{row['card']}.json").open("xb") as file:
            file.write(canonical(scene))
(Path(out)/"order").write_text("\n".join(cards)+"\n")
PY
    local builds=() reads=()
    while read -r card; do
        builds+=(--case "$native/build-$card.json")
        reads+=(--case "$native/check-$card.json")
    done < "$native/order"
    initialize_server "$native/one" forge "$port"
    run_lab "$native/one" "$J8" "$group" "${slices[@]}" "${builds[@]}"
    python3 -B tools/instance.py snapshot "$native/one" "$native/cold"
    initialize_server "$native/two" forge "$((port+1))" --restore "$native/cold"
    run_lab "$native/two" "$J8" "$group-read" "${slices[@]}" "${reads[@]}"
    local -a chosen
    mapfile -t chosen < "$native/order"
    python3 -B adapters/blueprint/audit_matrix.py --fixtures "$FIX" --cards "${chosen[@]}" \
        --build-root "$native/one/mtb" --run-id "$group" --verify-root "$native/two/mtb" \
        --verify-run-id "$group-read" --snapshot "$native/cold" --jar "$MAIN" --out "$R/$group-matrix.json"
}
native_group native 25813
```

每张复核 `results.scan.total=0`，`solid`、`sourceSha256` 与私有索引相符，`unloaded=0`。T01 先故意拆一格，再修复后复核。T02 保留障碍并分开查净空。重读任务不允许重新放块。此前两个完整矩阵分别有 219 和 190 条断言。若新版本有变化，以所用脚本的独立断言为准，解释差异。

## P0-3 · 关闭、只读和卸载

从 P0-2 的同一冷快照分别恢复四份环境。该组刻意不传写授权。分别交回进程退出状态、是否出现 MTB_READY、`status.json`、运行目录数量与 `idle.json`。

```bash
for mode in disabled active refused uninstalled; do
    D="$W/idle-$mode"
    jars=()
    if [[ "$mode" != uninstalled ]]; then jars=(--jar "$MAIN"); fi
    python3 -B tools/instance.py init "$D" --pack "$PACK" --profile forge --port 25815 \
        --eula-accepted --restore "$W/cold" "${jars[@]}"
    flock -w 1200 "$LOCK" python3 -B tools/instance.py serve "$D" --java "$J8" \
        --probe "$mode" --probe-samples 6 2>&1 | tee "$R/idle-$mode.log"
    cp -- "$D/supervisor/idle.json" "$R/idle-$mode.json"
done
initialize_server "$W/optional" forge 25816 --jar "$GT" --jar "$GTUI" --jar "$QA"
run_lab "$W/optional" "$J8" optional --case scenarios/actors/box-reload.json
```

- `active` 只读 READY、`writes=false`、零任务。`disabled` 和 `refused` 分别记录关闭和错误标记拒绝。`uninstalled` 没有 MTB 模组，仍能加载该普通世界并保存，后三组均不产生桥接任务。若控制台时间解析不兼容，保留完整本轮日志与最后退出状态，不能用空结果补零。每个 `forge tps` 样本是最近 100 tick 的均值，六个均值的 P95 不等于单刻 P95。
- `optional` 是仅有适配器但没有其上游的降级对照。检查 `environment.json` 无 `gt.* / gtclient.* / qz.*` 能力、箱子正常。与 `native` 纯主包对照。若启动时发生可选类链接失败，记录具体模组和异常，不能直接删掉该项。

## P0-4 · Qz 正式投影、施工和重进

### 双端依赖与 19 卡只读验证

在精简 Forge 里运行。用专服和客户端独立的停止状态副本，只暂存原件，绝不重编码。以下函数也可给 P2 的独立 GTNH 组合使用。扩展工业和装饰插件没有默认安装。

```bash
prepare_architect() {
    local server="$1" client="$2" profile="$3" port="$4"
    initialize_server "$server" "$profile" "$port" --jar "$CLIENT" --jar "$QA"
    pair_roster "$server"
    prepare_client "$client" "$profile" "$QA"
    local options=()
    if [[ "$profile" == gtnh ]]; then options=(--lwjgl3); fi
    for target in "$server" "$client"; do
        cp -- "$QZ"/qz_architect-0.1.0-beta3.jar "$QZ"/qz_uilib-*.jar "$target/mods/"
        if [[ "$profile" == gtnh ]]; then
            cp -- "$QZ"/qz_uilib_compat-1.0.0-beta4.jar "$target/mods/"
        else
            cp -- "$M/deps/+unimixins-all-1.7.10-0.3.1.jar" "$target/mods/"
        fi
        python3 -B adapters/qz/check_deps.py --installed "$target/mods" "${options[@]}"
    done
    python3 -B adapters/qz/cards.py stage --fixtures "$FIX" --server "$server" --client "$client"
}
QS="$W/qz"
QC="$W/qz-client"
prepare_architect "$QS" "$QC" forge 25817
python3 -B scenarios/qz/suite.py --fixtures "$FIX" --mode read --export "$W/reads"
read_args=()
for cardfile in "$W/reads/"*-read.json; do read_args+=(--case "$cardfile"); done
test "${#read_args[@]}" -eq 38
python3 -B tools/cloud.py --lock "$LOCK" --server "$QS" --java "$J8" --reserve-mib 1536 --run-id qread "${read_args[@]}"
for task in "$QS"/mtb/runs/qread.*-read; do
    python3 -B scenarios/qz/audit.py "$task" --fixtures "$FIX"
done | tee "$R/qz-read.jsonl"
```

`qread` 为只读服务端任务，19 份每份 4 条断言。身份、页数、原卡 SHA、材料及尺寸须与独立模型相符。首次运行的 `environment.json` 应有 `writes=false`。只读验证不能替代施工。

### T01/T02 操作与故障矩阵

```bash
mkdir "$W/small"
export_qz() {
    local card="$1" mode="$2"
    shift 2
    python3 -B scenarios/qz/run.py "$card" --fixtures "$FIX" --mode "$mode" \
        --export "$W/small/$card-$mode.json" "$@"
}
export_qz T01 build --samples 40 --capture
export_qz T02 build --samples 40 --capture
export_qz T01 damage --at 304 80 128
export_qz T02 shortage --at 400 80 128
export_qz T02 project --anchor 2 0 4 --at 612 80 128 --mirror x --rotation 270
run_view "$QS" "$J8" qsmall "$QC" --allow-capture \
    --case "$W/small/T01-build.json" --case "$W/small/T02-build.json" \
    --case "$W/small/T01-damage.json" --case "$W/small/T02-shortage.json" \
    --case "$W/small/T02-project.json"
for task in "$QS"/mtb/runs/qsmall.T*; do
    python3 -B scenarios/qz/audit.py "$task" --fixtures "$FIX"
done | tee "$R/qz-small.jsonl"
for code in T01 T02; do
    built="$QS/mtb/runs/qsmall.$code-build"
    uuid=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["results"]["project"]["instance"])' "$built/summary.json")
    export_qz "$code" reload --instance "$uuid" --samples 40
done
python3 -B scenarios/qz/run.py T02 --fixtures "$FIX" --at 660 80 128 --supply-mode slots \
    --batch-items 20 --export "$W/small/slots.json"
run_view "$QS" "$J8" qagain "$QC" --case "$W/small/T01-reload.json" \
    --case "$W/small/T02-reload.json" --case "$W/small/slots.json"
for code in T01 T02; do
    python3 -B scenarios/qz/audit.py "$QS/mtb/runs/qagain.$code-reload" --fixtures "$FIX" \
        --built "$QS/mtb/runs/qsmall.$code-build"
done
python3 -B scenarios/qz/audit.py "$QS/mtb/runs/qagain.T02-build" --fixtures "$FIX"
```

| 场景 | 独立期望 |
| --- | --- |
| T01 | 默认旋转 90° 后 19×11×13，7 种材料、979 实放、1,738 保留，投影前后世界不变，完工扫描 2,717 格零差异 |
| T02 | 5³，53 实体占位，保留格原障碍不抹除，净空唯一障碍 [209,81,128] |
| T01-damage、T02-shortage | 前者完工后拆除一个已知方块，唯一缺失 [322,80,132]。后者只发 52 件，Qz 报 PARTIAL 和 COMPLETE_WITH_ERRORS，世界与宿主一致定位 [402,84,132] |
| T02-project、逐槽装填 | K 指向 [612,80,128]，X 镜像并旋转 270°，空投影移除且不供料、不施工。另一次正式施工按 20、20、13 件三批扣料，核对每槽及累计 |
| 重进 | 同一测试实例和用户，新世界会话，UUID、卡片、变换和位置不变，无重新发料、补料和施工 |
| 视觉 | 对比 `emptyImage / projectionImage / completeImage` 的 PNG、设备、相机和性能。区分客户端报告“投影活动”与画面可见性。无法目视确认时单列待复核 |

## P0-5 · 完整 GTNH 空载基线

在首次启动前配对白名单，供后续 P1 使用。前两轮只启专服，不启动客户端。GTNH 使用 Java 21。

```bash
GS="$W/gtnh"
GC="$W/gtnh-client"
initialize_server "$GS" gtnh 25818 --jar "$CLIENT" --jar "$GT" --jar "$GTUI"
pair_roster "$GS"
run_lab "$GS" "$J21" gtfresh --gt-fixtures --gt-id gtbase --gt-phase discover --gt-phase fixtures --gt-phase ports
run_lab "$GS" "$J21" gtreload --gt-id gtbase --gt-phase reload --gt-phase ports
for tag in gtfresh gtreload; do
    python3 -B tests/gt/expect_ports.py --root "$GS/mtb" --task "$tag.ports" \
        --expect tests/gt/ports-expected.json > "$R/$tag-ports.json"
done
```

`gtbase.discovery` 只观察。`fixtures` 14 断言，8 个连续真实 tick，不补造采样。空电炉 2,048 EU 容量、输入总线 5 槽、空输入仓 16,000 mB、EV 能源仓 2,048 EU/包及 16,896 EU 容量。重复提交只有 4 条放置确认。占用 [104,120,104] 返回 GT_OCCUPIED，禁用设备 [108,120,108] 返回 INVALID_ARGUMENT。重启后 `reload` 12 条断言，比对逻辑名、方块、meta、坐标、面向与会话。两轮各查 4 台设备共 24 面，分别用 gtfresh.ports 和 gtreload.ports 核对 28 条断言及独立端口表。每轮还应有 ports-missing 负例 GT_NOT_MACHINE。未新增外部电网和生产流程时，不推断机器能量和订单的业务结果。

## P1-1 · 单端、截图、MCP 和重新登录

```bash
test -r /dev/dri/renderD128
test -x "$VGL"
FS="$W/view"
FC="$W/view-client"
initialize_server "$FS" forge 25819 --jar "$CLIENT"
pair_roster "$FS"
prepare_client "$FC" forge
run_view "$FS" "$J8" view "$FC" --preset visual --allow-capture \
    --case scenarios/client/pose.json,OBSERVED --case scenarios/client/visual.json,OBSERVED \
    --case scenarios/client/reject-actor.json,BLOCKED,PERMISSION_DENIED
run_view "$FS" "$J8" viewagain "$FC" --case scenarios/client/relogin.json
python3 -B tests/client/evidence.py --require-diagnostics \
    --require-restart "$FS/supervisor/lab-view/lab.json" "$FS/supervisor/lab-viewagain/lab.json" \
    "$FS"/mtb/runs/view.* "$FS"/mtb/runs/viewagain.* > "$R/forge-view.json"
prepare_client "$GC" gtnh "$GTUI"
run_view "$GS" "$J21" gtview "$GC" --preset visual --allow-capture \
    --case scenarios/gt-client/stage.json --case scenarios/gt-client/furnace.json \
    --case scenarios/gt-client/missing.json,BLOCKED,GT_BASELINE \
    --case scenarios/gt-client/unowned.json,BLOCKED,GT_WRONG_WINDOW
run_view "$GS" "$J21" gtagain "$GC" --case scenarios/client/empty-hand.json --case scenarios/client/relogin.json
python3 -B tests/client/evidence.py --require-diagnostics \
    --require-restart "$GS/supervisor/lab-gtview/lab.json" "$GS/supervisor/lab-gtagain/lab.json" \
    "$GS"/mtb/runs/gtview.{renderer,empty-hand,chest,reject-gui,capture} \
    "$GS"/mtb/runs/gtagain.* > "$R/gt-view.json"
python3 -B tests/gt-client/evidence.py "$GS/mtb/runs/gtview.furnace" > "$R/gt-panel.json"
python3 -B tests/live/mcp_acceptance.py --installed --server-python "$VP" --images-only \
    --root "$GS/mtb" --image-task gtview.furnace --step gui,detail,wide,side,diagonal,rear,front \
    --output "$R/gt-mcp-images.json"
python3 -B tests/live/mcp_acceptance.py --installed --server-python "$VP" --images-only \
    --root "$FS/mtb" --image-task view.capture --step detail,wide,rear,front,before,taken,returned \
    --output "$R/chest-mcp-images.json"
```

- 两端都要求游戏内 `GL_RENDERER` 含 `UHD Graphics P630`。记录 OpenGL 版本、分辨率、视距、帧率上限与 120 帧间隔。单独的 Xvfb 可能走 llvmpipe，不能当核显通过。
- `visual` 预设在 GTNH 先按原版热键槽逻辑选择空手，保留出生书。原生开箱、转移、归还和关窗 9 断言，旧箱 [296,96,296] 第 0 槽一块石头。重进 5 断言，必须同实例、新会话且有前轮干净的 `chest`。首次开箱本身失败时，后续读取成功也不能算成配对重登通过。
- `capture` 20 条断言。复查 7 张箱子图，包含 40° 特写、110° 广角、第三人称正背两面和取物前、取后、归还三张 GUI。无 GUI 请求 `CAPTURE_PRIVATE`，伪造角色 `PERMISSION_DENIED`，不得有图。单独检验未授权截图时，用前轮干净 `$FS` 和 `$FC`，下述任务无主动放置、无授权开关。
- 电炉用 P0 的现有设备，不重复 `setup`。准备机位 4 断言，`furnace` 26 条，查六个外观角度与 1 个 ModularUI2 窗口，挂钩到同一真实容器和 `gt.read`，空载、库存、能量、朝向不变。`missing` 和 `unowned` 为预期拒绝。PNG 回传与归档逐字节一致。另逐张检查缺贴图、文字溢出、遮挡和视角，独立记录人工评价，不能用图像推导交易成功。

```bash
python3 - "$W/deny-shot.json" <<'PY'
import json,sys
scene=json.load(open("scenarios/client/reject-gui.json"))
scene["requestId"]="no-consent"
del scene["steps"][0]["gui"]
with open(sys.argv[1],"x") as stream:
    json.dump(scene,stream)
PY
run_view "$FS" "$J8" nocapture "$FC" --case "$W/deny-shot.json,BLOCKED,PERMISSION_DENIED"
test ! -e "$FS/mtb/runs/nocapture.no-consent/visual"
```

## P1-2 · 双端同箱争抢

两套游戏目录、两个白名单身份。每轮新实例。不开截图。首次 Forge 1 轮，GTNH 同一候选包计划 3 轮，资源和共享队列允许时扩至 5 轮。避免反复运行到刚好出现 PASS 为止。先定义函数。

```bash
run_duo() {
    local tag="$1" profile="$2" java="$3" port="$4"
    local server="$W/$tag" ga="$W/$tag-a" gb="$W/$tag-b"
    local launch_rc=0 audit_rc=0 mem_rc=0
    python3 -B tools/memory_plan.py --profile "$profile" --clients 2 --reserve-mib 1536 \
        > "$R/$tag-memory.json" || mem_rc=$?
    cat "$R/$tag-memory.json"
    if [[ "$mem_rc" != 0 ]]; then
        printf 'NOT_RUN memory_plan=%s\n' "$mem_rc" > "$R/$tag.exit"
        return "$mem_rc"
    fi
    initialize_server "$server" "$profile" "$port" --clients 2 --jar "$CLIENT"
    pair_roster "$server"
    prepare_client "$ga" "$profile"
    prepare_client "$gb" "$profile"
    run_view "$server" "$java" "$tag" "$ga" --peer-game "$gb" --preset duo || launch_rc=$?
    local strict=(--require-diagnostics --require-timeline --require-slot-evidence --require-frame-sync)
    if [[ -d "$server/mtb/runs/$tag.renderer" ]]; then
        python3 -B tests/client/evidence.py "${strict[@]}" "$server"/mtb/runs/"$tag".* \
            > "$R/$tag-audit.json" 2> "$R/$tag-audit.err" || audit_rc=$?
    else
        audit_rc=2
    fi
    printf 'run_view=%s evidence=%s\n' "$launch_rc" "$audit_rc" | tee "$R/$tag.exit"
    [[ "$launch_rc" == 0 && "$audit_rc" == 0 ]]
}
```

准备前先用相同预留量查看内存，若不足或未知则留下独立记录，未解包、未拿锁，批次按 `NOT_RUN` 交回。实际启动仍在锁内复算。只有该次锁内的拒绝才有 `lab.json` 和 `NOT_STARTED`。下表每行是独立命令。确认上一轮退出和停服状态再运行下一行。若第一轮 GTNH 因资源不足未启动，后两轮在资源不变时保留 NOT_RUN，并继续其他独立组。不要重复准备两套客户端来证明同一个内存缺口。

| 轮次 | 在已恢复环境的 Bash 中执行 |
| --- | --- |
| Forge | `run_duo pairforge forge "$J8" 25820` |
| GTNH 1 | `run_duo pairgt1 gtnh "$J21" 25821` |
| GTNH 2 | `run_duo pairgt2 gtnh "$J21" 25822` |
| GTNH 3 | `run_duo pairgt3 gtnh "$J21" 25823` |

1. `renderer` 为观察。`parallel` 双方各 120 帧，采样窗口重叠大于 0，核显与内存余量分别记录。`reject-multiview` 要求 CAPTURE_PRIVATE 且不保存 PNG。先在空箱得到 STACK_MISMATCH，再用同一会话和 runId 的 parallel-cleanup 做 10 条断言。`parallel-chest` 8 断言，两端对应同一个实际箱子。`parallel-race` 12 断言，服端 [主,次,箱] 变化只能为 [+1,0,−1] 或 [0,+1,−1]。
2. 审核 `results.dual.stages.click` 的两个 `before / slotCanTake / clickReturnedStack / immediateCounts / predictedCounts / sourceAlreadyEmpty`，再比较 `stages.sync` 与 `server.after`。两端都在点击时看到物品才可记作争抢样本。若 `bothSawStackAtClick=false`，单列先后同步。点击返回空栈和本地预测未移动都不能决定交易结果。
3. `CLIENT_DESYNC` 或 `CLIENT_TIMEOUT` 属于本组实际异常，`lab.py` 非零退出是正确的报警。保留 `firstDifference.phase / participant / xyz / expected / actual / serverCounts / click / sync`、`elapsedClientTicks`、整个 `events.jsonl` 与 `repro.json`。保留原始非零退出码及 `.err`。单独复核时按[历史客户端差异诊断](0.3.0-修订复测.md)选择失败对应的专项参数，另存文件，仍是 BLOCKED。旧记录 `duogt03` 在第 200 tick 的 viewer2 仍为 [0,1]，服务端计数 [1,0,0]，另一轮 `duogt04` 两端同步成功。
4. 核对双方预热与统一开窗的 `frameSync`，对照槽 0 的 `slotTrace` 及 `worldEnd / server` 两个刻末采样。观察不到的区间保留缺口。原版交易处理刻仍未知。不得凭这组数据声称同刻到达或坐实具体模组。若需定位，再交回独立的只读观测需求，包含两次原版交易、槽位变更和确认的实际刻。不要通过反射、模拟鼠标或任意改写第三方状态消除异常。

## P2 · 完整建筑与性能矩阵

### 原生与 Qz

```bash
native_group remaining 25824
python3 -B scenarios/qz/groups.py --fixtures "$FIX" --export "$W/grid" > "$R/grid-plan.json"
python3 -B scenarios/qz/groups.py --fixtures "$FIX" --verify "$W/grid" > "$R/grid-verified.json"
cmp "$R/grid-plan.json" "$R/grid-verified.json"
build_group() {
    local name="$1" tag="grid-$1" code file
    local cards=() opts=()
    case "$name" in
        small) cards=(T03 T04 T05-{01..08} T06) ;;
        T00|A02|T07|C02|C01|A09) cards=("$name") ;;
        *) return 2 ;;
    esac
    for code in "${cards[@]}"; do
        file="$W/grid/$code-build"
        if [[ "$code" == C01 || "$code" == A09 ]]; then
            opts+=(--case "$file-before.json" --case "$file.json" --case "$file-after.json")
        else
            opts+=(--case "$file.json")
        fi
    done
    run_view "$QS" "$J8" "$tag" "$QC" "${opts[@]}"
    for code in "${cards[@]}"; do
        python3 -B scenarios/qz/audit.py "$QS/mtb/runs/$tag.$code-build" --fixtures "$FIX" \
            > "$R/$tag-$code-audit.json"
    done
}
build_group small
for code in T00 A02 T07 C02 C01 A09; do
    build_group "$code"
done
```

`grid-small` 的 11 张小卡按独立坐标串行执行。另 6 张各自重启专服和客户端，C01 与 A09 保持三段顺序。总计 17 卡、21 个任务、7 次启动。同组卡片的帧时属于同一进程，不能用作独立冷启动对照。原料仍走正式逐槽投料。

上一段如遇失败，先停服对账。另起会话时只执行尚未开始、经核实可独立运行的卡。完成后无论是否缺卡，都从以下汇总命令继续。若分散在多个根，按实际情况为两次汇总都增加 `--additional-root`。

```bash
ids=(qsmall grid-small grid-T00 grid-A02 grid-T07 grid-C02 grid-C01 grid-A09)
MAIN_SOURCE="$(python3 -c 'import json,sys,zipfile; print(json.loads(zipfile.ZipFile(sys.argv[1]).read("mtb/build.json"))["sourceSha256"])' "$MAIN")"
QZ_PIN=(--require-clean --expected-commit "$COMMIT" --expected-source-sha256 "$MAIN_SOURCE"
        --expected-jar-sha256 "$(sha256sum "$MAIN" | cut -d' ' -f1)")
json_rc=0
md_rc=0
python3 -B scenarios/qz/report.py --root "$QS/mtb" --fixtures "$FIX" "${QZ_PIN[@]}" --run-id "${ids[@]}" > "$R/qz-matrix.json" || json_rc=$?
python3 -B scenarios/qz/report.py --root "$QS/mtb" --fixtures "$FIX" "${QZ_PIN[@]}" --run-id "${ids[@]}" --markdown > "$R/qz-matrix.md" || md_rc=$?
printf 'JSON=%s Markdown=%s\n' "$json_rc" "$md_rc" | tee "$R/qz-matrix.exit"
```

- 上述清单使用 P0 的 T01/T02 与 P2 的另 17 张，不重复选 `qagain.T02-build`。`report.py` 在缺卡时以 1 退出并输出部分报告，保存 JSON 与 Markdown 两种格式。缺项时分别运行，不可只看最后退出码。之前跨版本的 17/19、1,546,158 格和 124,756 件只是开发基线，不得混入新包成绩。
- C01 为 875,037 格、42,391 件。A09 为 3,477,969 格、202,955 件。三任务 `-before → -build → -after` 必须同会话、有顺序、同原卡 SHA、同原点。必须有工前全空、完整施工收据、完工全图零差异。中间任务单独 PASS 不能记整卡通过。若大卡已过小时级预算，等待原任务停止并查进度、未确定数与现存材料，严禁盲目重复扣料。
- 总量期望 19 张、5,899,164 格、370,102 个放置位置、5,529,062 个保留位置。A09 默认 145 批。保留位置包括样本重复和未要求建造的格，不是有效机器数。核对 `itemsUsed / placed / itemsUncertain / missing / errors / conflicts`、批次回执与模型，区分自动算料和 `fillMaterial`。
- `QZ_CHANNEL_CLOSED`、分片回执超时、卡片无法识别、`INDETERMINATE` 都要暂停该现场，保留最后确认和冷快照。在停止的副本上另建空实例继续其他卡，重建同一任务前先核对是否已实际施工。`report.py --additional-root` 可以跨多个独立归档根汇总，禁止同一卡挑选多次成功结果。
- 历史 T07 近场曾在放置 18,007 件后中断，远机位在另一轮成功。A02 完工 40 帧 P95 曾达约 568 ms，重进 200 帧约 19 ms。以候选包核对相同种子、硬件、视距、分辨率、限帧、位置和采样长度，分别记录空场、投影、完工和重进的中位数、P95、峰值、实际耗时、样本量和可得的内存/区块信息。观察机位和施工待机位分开，`observe.performance` 与 `client.frames` 是先后两个采样窗口。要对比扫描中帧时应另加并发采样能力，当前只报告扫描切片本身，不能伪造重叠。无事先定义阈值就只给数据。

### A02 同机位重进

仅在 `grid-A02.A02-build` 已通过单卡审计且干净停服时执行。使用该任务真实所在的 `QS` 和配对 `QC`，保持原 UUID 和默认网格坐标。此项单独收集重进数据，不加入 19 卡建造统计。

```bash
built="$QS/mtb/runs/grid-A02.A02-build"
python3 -B scenarios/qz/audit.py "$built" --fixtures "$FIX"
uuid=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["results"]["project"]["instance"])' "$built/summary.json")
python3 -B scenarios/qz/run.py A02 --mode reload --at 1600 80 1248 --instance "$uuid" \
    --samples 40 --fixtures "$FIX" --export "$W/A02-reload.json"
run_view "$QS" "$J8" qa02again "$QC" --case "$W/A02-reload.json"
python3 -B scenarios/qz/audit.py "$QS/mtb/runs/qa02again.A02-reload" --fixtures "$FIX" \
    --built "$built" > "$R/qa02again-audit.json"
```

核对两轮 `camera` 机位 [1640,199,1338]、yaw 180°、pitch 43°，新世界会话及无再次施工。两轮的 `completeFrames` 和 `completeTicks` 各采样 40，和本轮空场、投影对齐。历史重进为 200 帧，只作参考。T01 和 T02 也在 `qagain` 重进时各采 40 帧及 40 tick。

### 组合实例和独立 setup

```bash
initialize_server "$W/setup" gtnh 25826 --jar "$GT"
run_lab "$W/setup" "$J21" setup --gt-fixtures --case scenarios/gt-client/setup.json
prepare_architect "$W/combined" "$W/combined-client" gtnh 25827
run_view "$W/combined" "$J21" combined "$W/combined-client" --allow-capture \
    --case scenarios/client/empty-hand.json --case "$W/small/T01-build.json" --case "$W/small/T02-build.json"
for code in T01 T02; do
    python3 -B scenarios/qz/audit.py "$W/combined/mtb/runs/combined.$code-build" --fixtures "$FIX"
done
```

`setup` 独立检查电炉环境准备，避免在 P0 的既有设备上重复创建。组合组使用 GTNH 自带 UniMixins 和额外 Compat，不能重复安装前者。记录所有模组版本、上游摘要和实际装载。工业/装饰 beta2 扩展是另一种组合，无安装和实际断言时只列 NOT_RUN。不得把原版材料施工推断为 GT 仓或 BioTech 结构成型。

### 结构化结果与停机核查

完成本单与[四项增补](下一版-增量复测.md)后，在本轮解压包根运行以下命令。审计只读取本次工作根下一层和两层的专服批次，生成 `index.json` 和 `index.md`。命令中显式列出预期批次，保留未跑项。如果资源不足，停止后仍运行本段，按结果说明原因。重做索引时换新输出目录。

```bash
expected=(base restored native native-read optional qread qsmall qagain gtfresh gtreload
          view viewagain gtview gtagain nocapture pairforge pairgt1 pairgt2 pairgt3
          remaining remaining-read qa02again setup combined walkfirst walksecond survey backforge backgt)
expected+=(grid-small grid-T00 grid-A02 grid-T07 grid-C02 grid-C01 grid-A09)
audit_rc=0
python3 -B tools/audit_lab.py --work "$W" --release RELEASE.json --out "$R/batches" \
    --expect "${expected[@]}" || audit_rc=$?
printf 'audit_lab=%s\n' "$audit_rc" | tee "$R/batches.exit"
if [[ -f "$R/batches/index.json" ]]; then
    python3 -B tools/timings.py --index "$R/batches/index.json" --out "$R/time-tasks"
fi
python3 -B tools/timings.py --work "$W" --out "$R/time-labs"
find "$W" \( -name owner.lock -o -name .mtb-client.lock -o -path '*/supervisor/process.json' \) -print
```

- `CONSISTENT` 仅说明批次记录、来源和已引用回执相符，不是业务验收。核对程序不独立重演断言，不扫描未被引用的任意任务，不覆盖四个 idle 探针、人工画面和专项证据。务必另附 `idle.json`、MCP、Qz、原生、GT 和客户端专项审计。若返回 `REVIEW`，保留原始退出码和失败样本，按 `issues / missing` 逐条说明。缺批次为 NOT_RUN，未启动为 NOT_STARTED，实际游戏判定原样保留。输出目录也应保持私有。
- 有残留时先确认是哪一轮。运行器仍在时由原操作方正常结束，只能对本轮受控专服用 `python3 -B tools/instance.py stop "$S"`，将变量换为已核对的实例路径。不要删除锁、覆盖运行中存档、终止无关进程或重启 CT。没有 `clean=true` 的副本不得做冷快照。用户的其他会话可能紧接着取得共享锁，以本轮进程已退出为准。
- 排队中断、断线或客户端等待超时先按原 `taskId` 查询和对账。保存 `environment.json / scenario.json / events.jsonl / summary.json / world-diff.json / report.md` 和失败时的 `repro.json`，投影或 UI 另留 `visual/`。`repro.json` 仅为到失败动作的前缀，不保证最短，不自动回放。
- 测试记录只公开脱敏摘要，私有目录通过已有受控通道交回。建议私有根 `runtime/evidence/ct112/<本轮批次>/`，公开总表 `docs/tests/<日期>-<提交短号>.md`。不要覆盖 `ct112-2026-12-21.md` 和此前的失败样本。

## 回报模板

```markdown
# MTB 候选复测 · YYYY-MM-DD

- 源码提交、ZIP SHA-256、组件完整摘要清单位置
- MC / Forge / GTNH / Java / Python / Qz / SDK / MCP 版本
- 主机、GL_RENDERER、分辨率、视距、堆、最小可用内存
- P0 可否移交，P1 与 P2 的独立判断，未完成项与阻塞原因

| 组 | runId / taskId | 角色与执行侧 | 预期 | 实际状态 / 结论 | 断言 | 证据 | 停服 |
| --- | --- | --- | --- | --- | ---: | --- | --- |
| P0-2 | | | | | | | |

## 异常与恢复
记录首个失败步骤、预期/实际、XYZ、最后确定状态、前后库存、重放条件、是否重复出现。说明能确认的现象，另列待验证原因。

## 覆盖与性能
原生、Qz、GT、BioTech 各自列项。双端列出所有轮次和两人点击时看到物品的有效样本数。给出帧时、服务器刻、样本长度、MCP 调用次数、截图数、等待时间及干预点。没有人工基线时不计算节省比例。
```
