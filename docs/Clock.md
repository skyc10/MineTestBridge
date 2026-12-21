# 原速逐刻计时

`observe.clock` 在 Forge 专服每次 ServerTickEvent.END 读取一次计数和单调时钟。使用只读身份即可，不加载区块，不修改世界。观察操作本身不改变调度。可选 [整刻调度](TimeControl.md) 仅作用于自己的独立步骤，使用同一组原速样本核对主循环、世界更新和真实耗时。

| 参数 | 约束 |
| --- | --- |
| `ticks` | 2 至 1201，表示采样点数。测量 40 个间隔需 41 个点。每个任务最多请求 4096 个点，且不得超过场景的刻预算。还要为排队、动作和断言留出时间。 |
| `stopAtGapMs` | 可选的 1 至 60000 整数。相邻两点间隔达到此值时结束采样，保留触发点。只停止这个动作，专服和后续步骤继续运行。 |

执行[基准场景](../scenarios/time/baseline.json)可核对 41 点、40 个间隔、世界刻跨度、无计数跳变和七条独立断言。不要对单次运行硬性要求墙钟恒为 20 TPS。用[观测场景](../scenarios/time/watch.json)捕捉 150 毫秒以上的间隔。观测场景预期 OBSERVED，无独立断言。

```sh
python3 -B -m mtb run scenarios/time/baseline.json --fresh --wait 60
python3 -B -m mtb run scenarios/time/watch.json --fresh --wait 100
```

每行 `samples` 包含 MTB 会话刻 `tick`、原版主循环有符号 32 位计数 `serverTick`、主世界总刻 `worldTick` 和从首点起算的纳秒数 `elapsedNs`。总刻与昼夜时间分开。首点相对时间为零。原版计数自然回绕仍计连续。汇总的 `discontinuities` 统计原版计数或世界刻增量不为一的间隔数，任一异常都留在样本中。桥接回调漏刻则直接报告 OBSERVATION_GAP。

`maxGapNs` 为最长间隔，`stopReason` 取 COMPLETE 或 GAP。到达阈值与最后一点同时发生时按 GAP 记录。平均采样频率可按 `(count-1) × 10⁹ / elapsedNs` 计算，分母为零时无频率结论。间隔包含等待、调度和其他模组耗时。分析主循环计算耗时请同时参考 `observe.performance`。长暂停中没有新采样，必须等下一刻到来才能判断间隔，任务墙钟超时或停服仍可能先终止任务。

第一轮回归在隔离 Forge 开发构建进行，未安装客户端或 GT。需要同时比较机器生产和钟表时，分开的场景无法证明采样时间重合。
