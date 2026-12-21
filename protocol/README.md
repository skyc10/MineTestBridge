# MTB 1.0 开发契约

## 0.5.0 扩展

`gt.powerSetup` 的 `shortBatch` 和 `fullStack` 通过 `exclusiveTrue` 声明不能同时为真。新增两个 GT 故障动作及四个可选 BioTech 手册动作。SDK/MCP [批次](../docs/Batch.md)在同一会话中逐条提交普通 1.0 场景，保留单任务的终态与摘要。批次期望和步骤依赖不进入游戏动作。


JSON 使用 UTF-8 无 BOM、无重复键。每个实例有独立 mtb/ 交换根，SDK 使用 MTB_ROOT 指向此目录。只交换数据。标识符 runId、requestId、step.id、actor.id、worldSession 取 [A-Za-z0-9][A-Za-z0-9_-]{0,63}，拒绝 Windows 设备名。动作与能力用点分名称。世界坐标整数 XYZ。所有操作按服务端上限审核。

## 场景

顶层必需 protocol="1.0", runId, requestId, worldSession, actor={id,kind}, limits={ticks,seconds,maxBlocks,maxChunks}, steps=[{id,op,...}]。可选 requires=[op,...] 与 actors=[{id,kind},...] 用于额外角色。kind 为 server_actor / fake_player / real_client。服务端策略分配权限，脚本不可指定。交接 02-接口与验收 的箱子向量原样接受。动作表 protocol/actions.json 按 op 映射 {"mode":"observe|fixture|interact|fault|control","required":{"at":"pos",...},"optional":{"...":"..."}}。类型 pos、key（注册名）、id、str、bool、int、number（数值，排除布尔量）、nat（非负）、positive、meta（0..15）、strings、object、array、any。拒绝未知字段。assert.equal 的 field 为先前 stepId.path，expected 是 JSON 值。assert.range 为闭区间，assert.delta 为后减前，assert.total 检查独立给定的总量。仅接受前序输出路径，详见 [API](../docs/API.md)。前序箱子以 stepId.box 引用。限制 512 步，单个请求不超过 8 MiB，总预算 ticks 1..72000、seconds 1..3600、maxBlocks 1..4194304、maxChunks 1..256。服务端可收紧。

## 0.4.0 可协商扩展

新增 [GT 供电](../docs/GtPower.md) 五项操作和 [time.window](../docs/TimeControl.md)。不改变 1.0 的必选字段。可选适配器未启用时无相应能力。`sampling` 声明按刻轮询的最大间隔和每次位置成本，预检按起始样本加全部间隔计费。受控步骤所在任务标记 `mode=controlled_ticks`。环境的 `real_ticks` 表示默认调度。每次受控窗口单独标注请求速率、观察刻数与原速恢复证据。若存在 `coldSeal`，它是建立空白实例的清单摘要，与正式存档快照分开。

## 交换

开发分支在 1.0 动作表增加可协商的只读 `observe.clock`。请求方应先查 capabilities。每步 2 至 1201 个样本，任务内该动作的请求总量不超过 4096 且不超过 ticks 预算。可选 stopAtGapMs 取 1 至 60000 的整数，仅结束本次采样。结果和边界见[原速计时](../docs/Clock.md)。

- status.json 由服务端原子更新，含 protocol, worldSession, state ("READY"/"RUNNING"/"STOPPED"), tick, heartbeatMs (epoch), bounds={min:[...],max:[...]}, limits, capabilities=[op,...], actors, adapters, mods, currentTask。每次启动生成新会话。
- taskId = runId + "." + requestId。SDK 先原子独占写入 requests/<taskId>.json，为场景本身。规范字节为 Python json.dumps(sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode('utf-8')，无末尾换行。摘要为这些字节的 SHA-256。同号不覆盖。SDK 再原子创建 inbox/<taskId>.ready 空文件。cancel/<taskId>.cancel 空文件请求取消。路径均固定，使用安全目录。服务端终态前留存请求，写日志前不执行动作。
- runs/<taskId>/ 下保存 scenario.json, environment.json, events.jsonl, world-diff.json, summary.json, report.md。summary.json 最后原子发布，含 taskId, runId, requestId, worldSession, protocol, state, verdict, results（按 step.id 的对象）, assertions（计数）, firstDifference（可空，含 step,code,message,xyz,field,expected,actual 中适用项）, evidence。progress.json 含 state,step,tick。事件 seq 从 1 起，含 tick, timeMs, step, op, actor, requestId, type, data。提交返回 taskId,sha256,duplicate。终态 FINISHED / REJECTED / CANCELLED / TIMED_OUT / INDETERMINATE，结论 PASS / FAIL / BLOCKED / UNSUPPORTED / NOT_RUN / OBSERVED。无断言的成功观测为 OBSERVED。
- SDK 发现和快照也使用场景。discover 参数 kind=blocks/items/recipes/mods/fields, namespace 可选, offset/limit 可选。world.scan 参数 at, size (XYZ 正数)，默认不加载。动作仅在主线程执行。MCP 工具与交接单同名，stdio 无额外 stdout。observe.series 同步采样注册字段。wait.machine 和 wait.block 以服务端 tick 判断连续稳定条件。

## 平台内部签名

使用 com.google.gson 2.2.4 与 Java 8。游戏层包 mtb.forge，类放 platform/forge1710/src/main/java/mtb/forge。集成层传入每任务唯一 ForgeContext ctx，public final WorldServer world, JsonObject scenario, String actorId, String actorKind, long tick (每刻更新), ActorOps actors, Map<String,JsonObject> results。void check(int x,int y,int z) 检查区域与区块预算，void load(int x,int y,int z) 检查并持有区块，void requireLoaded(int x,int y,int z) 检查且不隐式加载，void charge(int count) 扣除位置预算，boolean allowed(String actorId) 确认权限。mtb.core.Problem extends RuntimeException 构造 (String code,String message) 或 (String code,String message,int x,int y,int z)。mtb.core.Json 静态方法 obj(Object... keyValuePairs) 返回 JsonObject，arr(Object... items) 返回 JsonArray，pos(JsonObject step,String field) 返回 int[]。动作处理 JsonObject execute(ForgeContext ctx,JsonObject step)，返回 null 表示下一刻以同一步继续。无需跨任务保留临时字段。读写游戏对象仅在主线程进行。
