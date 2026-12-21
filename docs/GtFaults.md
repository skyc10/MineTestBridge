# GTNH 工业故障链

适用 Minecraft 1.7.10、GTNH 2.9.3、GT5U 5.09.54.279 和 MTB 0.5.0。沿用 [LV 电炉和电池箱](GtPower.md) 的建机限制。每项测试使用同一任务刚装好的两台设备。所有生产、充放电与原版漏斗搬运都靠游戏正常更新。这里验证的是服务器端模拟角色和设备行为，未覆盖联网玩家工具耐久、客户端点击或 GUI。

## 断供和复电

- [power-trip.json](../scenarios/gt/power-trip.json) 在 `[104,116,104]` 安装 LV 电炉，在东邻安装电池箱。投入 1 份圆石，在首个订单开始后切断供电。在设备缓存耗尽后，等待至少 200 刻取样，再等待至少 80 刻复核。要求电炉缺电停顿、输出为空、电池箱仍有电且输出未朝向电炉。复电后核对 1 份无标签的普通石头、原料耗尽、机器回到空闲，共 26 条断言。
- `gt.powerCut` 和 `gt.powerRestore` 是服务端故障操作，各只接受电炉坐标 `at`。必须启用 `--gt-fixtures` 与 `--writes`，主角色必须是可写的 `server_actor`。禁用后不注册。会话、任务、设备实例、设备类型、所有者、实际朝向和操作次序都要一致。用户不能指定任意方向、能量或进度。
- 断供从当前刻开始最多等待 100 刻，每次预扣 4 个位置。仅首炉实际运转、已完成 1–5 个加工刻、周期 128 刻、用电 4 EU/t、内部缓存不足以完成当前订单时允许切断。转向前额外预扣 14 个位置，检查电池箱其余相邻格为空。使用 GT 的 `onWrenchRightClick` 回调将电池箱从朝西改为朝东，复电反向执行一次。此处直接调用设备配置回调，未发放或消耗真实扳手。回执含同刻切换前的 `switch.before` 和切换后的设备、库存及电量。
- 未观察到合适的首炉时间窗口时拒绝动作。场景失败或中断后，设备可能保持断供状态。请保全现场并更换副本，不自动重试、不变更原设备以凑出预期。跨任务尝试复电会因缺失安装身份而失败。

## 连续生产和真实卸料

`gt.powerSetup` 可传 `shortBatch:true`，固定投入 8 份圆石，与 `fullStack:true` 互斥。两个场景都先由服务端角色潜行右键，在输出箱顶面向下安装一只原版漏斗。再用 `fault.power` 放置红石块锁漏斗，核对方向与锁定状态、设备输出以及目标箱和漏斗的空槽列表。撤去红石块后核对中途交付、继续生产、最终出货和角色手中无残留。

| 场景 | 电炉坐标 | 独立预期 |
| --- | --- | --- |
| [power-logistics.json](../scenarios/gt/power-logistics.json) | `[108,120,104]` | 22 条断言。阻塞期间电炉仍在加工，成品和原料合计 7 件，另有 1 件在制。解锁后由漏斗运到箱内共 8 件石头。 |
| [power-drain.json](../scenarios/gt/power-drain.json) | `[104,124,104]` | 24 条断言。自然生产出 64 件石头后再补 1 份圆石，满仓至少 200 刻，追加投入仍在原料槽。解锁后第 65 件继续生产。输出箱收到 64+1 件。 |

建机、初始投料、箱子及漏斗物品属于夹具。漏斗的实际放置是服务端角色交互。断供、恢复、红石锁和解锁是故障控制。输出槽与目标箱只读。短批只能验证暂时堵塞时的积压和持续加工。验证整栈满仓与第 65 件续单需单独跑长测。

## 复测

先核对同一发布包及官方专服包的摘要。以下在已接受 EULA 的专用隔离环境执行，沿用[云端锁和资源约束](Cloud.md)，变量 `PACK`、`J21`、`LOCK`、`W` 分别指向官方专服 ZIP、Java 21、已授权的共享重任务锁和新建私有运行目录。

```bash
set -eu
umask 077
S="$W/faults"
python3 -B tools/instance.py init "$S" --profile gtnh --pack "$PACK" --port 25774 \
  --eula-accepted --allow-writes --industry-fixtures \
  --jar dist/MineTestBridge-0.5.0.jar --jar dist/mtb_gt-0.5.0.jar
python3 -B tools/cloud.py --lock "$LOCK" --server "$S" --java "$J21" --writes --gt-fixtures \
  --reserve-mib 1536 --run-id faults --timeout 1000 \
  --case scenarios/gt/power-trip.json --case scenarios/gt/power-logistics.json
python3 -B tests/gt/fault_audit.py --root "$S/mtb" --run-id faults --cases trip logistics
```

如需复核持久化，首轮正常保存退出后重启原副本。关闭建机权限，保留区块加载权限。断供场景重读 9 条断言，短批交付场景重读 14 条。专项审计还对照同一安装、不同世界会话、重启前后的设备、库存及电量。

```bash
python3 -B tools/cloud.py --lock "$LOCK" --server "$S" --java "$J21" --writes \
  --reserve-mib 1536 --run-id faults2 --case scenarios/gt/power-trip-reload.json \
  --case scenarios/gt/power-logistics-reload.json
python3 -B tests/gt/fault_audit.py --root "$S/mtb" --run-id faults --reload-id faults2 --cases trip logistics
```

长测另起空白专服，沿用上述初始化参数和独立端口。替换运行号、场景与专项核查参数。重启后对应的场景为 `power-drain-reload.json`，共 14 条断言。

```bash
python3 -B tools/cloud.py --lock "$LOCK" --server "$LONG" --java "$J21" --writes --gt-fixtures \
  --reserve-mib 1536 --run-id long --timeout 1200 --case scenarios/gt/power-drain.json
python3 -B tests/gt/fault_audit.py --root "$LONG/mtb" --run-id long --cases drain
```

逐次核对停服记录的 clean、exitCode 与 [批次审计](../tools/audit_lab.py) 的来源、回执和任务完整性。专项核查只读已归档的场景、事件和结果，对照固定脚本、坐标、供电状态和物料。仅支持原速记录。若首项失败导致后续未执行，保留失败记录并取新实例逐项复测。只核查已执行项时显式传 `--cases trip` 或 `--cases logistics`。专项工具输出 CONSISTENT 表示指定任务的证据一致，无法替代未执行的用例。离线运行 `python -B tests/gt/check.py --jar dist/mtb_gt-0.5.0.jar` 检查权限、协议、字节码和合成回执。
