# GTNH 2.9.3 专服整刻调度实验

只在独立回环专服试验 GT 加工和桥接队列能否在受控窗口内继续推进。客户端、Qz、BioTech 和未验证的整合包都使用原速。默认不加载任何调度逻辑。精简 Forge 的配置见[原有调度说明](TimeControl.md)。

## 准入条件

- 需要官方 GTNH 2.9.3 专服包、Java 21、Forge 1614、无人在线、开启正版验证、空白白名单。只加入同版主包、GT 和时间适配器。启动器核对官方模组文件名和 SHA-256。时间适配器再次检查 GT5U 5.09.54.279、GTNHLib 0.11.60、DreamCraft 2.9.108、Hodgepodge 2.7.229、LWJGL3ify 3.1.0 和 GT 适配器版本。
- 启动器同时指定 `--writes --time-control --gt-time-experiment`，准备 GT 电炉还需要 `--gt-fixtures`。启动器负责传递 `mtb.time.control` 和 `mtb.time.gtnh`，不要手工绕过预检。服务端仅为获写权限的单个 `server_actor` 提供受控窗口。每个窗口开始和继续时检查游戏线程、在线人数和开关。
- 单次窗口 1 至 1,200 完整刻，目标倍率 1 至 3，首刻前额外静止最多 1,000 毫秒。任务总量仍限 4,096 受控刻和 3,000 毫秒额外静止。缺少能力、变换不匹配、时钟不连续或被中断均不可视为加速成功。若出现 `MTB_TIME_UNAVAILABLE` 或握手缺少 `time.window`，保留日志和进程回执，待停服后检查实际模组和变换器。不要在原任务上重发投料。
- 每个受控窗口返回 `scheduler=gtnh-2.9.3-experimental`。任务标记 `controlled_ticks`，默认环境仍显示 `real_ticks`。倍率为目标值，特别是单刻耗时高于 17 毫秒时，实际速率会降低。不得用此模式推算真实吞吐或网络同步。

## 复测

先核对发行 ZIP、JAR 与上游专服摘要。仅由接受 EULA 的操作者执行。下例使用 Bash、新建的私有实例路径 `$S`、官方包 `$PACK`、Java 21 路径 `$J21`、现有共享重任务锁 `$LOCK` 和已确认空闲的回环端口。需预留 [104,112,104] 与 [104,116,104] 两台设备及各自的安装净空。

```bash
set -eu
umask 077
python3 -B tools/instance.py init "$S" --profile gtnh --pack "$PACK" --port 25861 \
  --eula-accepted --allow-writes --jar dist/MineTestBridge-0.5.0.jar \
  --jar dist/mtb_gt-0.5.0.jar --jar dist/mtb_time-0.5.0.jar
python3 -B tools/cloud.py --lock "$LOCK" --server "$S" --java "$J21" \
  --writes --gt-fixtures --time-control --gt-time-experiment --reserve-mib 1536 \
  --run-id gtclock --case scenarios/gt/power.json --case scenarios/time/gtnh.json \
  --case scenarios/time/gtnh-power.json --timeout 1000
python3 -B tests/time/gtnh_audit.py --root "$S/mtb" --run-id gtclock
```

1. [原速电炉](../scenarios/gt/power.json)先在没有调度许可的情况下采集 200 个连续样本，专项核对要求完整的 128 刻加工轨迹。两组均由同版夹具备料，实际供电和出料依赖 GT 自然更新。
2. [时钟窗口](../scenarios/time/gtnh.json)先做一次限时单步，再测原速 100 个间隔、1 倍和 3 倍各 100 个受控刻。随后检查 40 个原速间隔。独立报告列出各段纳秒数与实测速比，不强行要求达到目标倍率。
3. [受控电炉](../scenarios/time/gtnh-power.json)在另一个坐标建立同规格产线，按目标 3 倍推进 200 个完整刻，再经 20 刻原速等待重读。逐端比较原速与受控任务的输入、输出、设备、朝向、空闲状态、缓存及电池箱总能量。受控组只验证端点，不能据此推断中间每刻的能量路径。
4. 核对停服记录 `clean=true`、退出码 0 和各轮来源。专项审计读取同一会话下三份场景、执行结果和确认事件，核实单步许可、刻差及自然恢复证据。只有一组场景或混合不同提交时保留 `REVIEW`。

## 异步验证边界

专服线程按刻发布进度，MTB 私有 I/O 队列约每 250 毫秒归档一次 `PROGRESS`。在 1 倍、3 倍和生产窗口分别核对不少于两个具有不同完成刻数的有序样本，并报告相邻回执最大墙钟间隔。观察到异步归档与游戏循环都在推进，只能证明这一条后台队列的活性。GTNH 各个模组的异步保存、区块生成、世界扫描和按墙钟调度的其他任务仍需专项对照。服务器忙、样本不足或时钟回拨时保留原始判定并检查证据。

离线运行 `python -B -m unittest discover -s tests/time -p test_gtnh_audit.py` 验证缺少样本、顺序错误、刻差和设备数据偏差。主检查的 Java 测试还覆盖循环形状、重复变换、单次许可、倍率上限和恢复。
