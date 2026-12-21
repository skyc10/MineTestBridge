# 从注册表回执整理下一组只读场景

`discovery-plan` 从一份已完成的观察中提取命名空间与 GT 配方表名，按命名空间组织后续查询。场景生成无需运行新的游戏任务。它不写入队列，不加载区块，不读取客户端，也不推断独立预期。每个新场景只有在另行提交并正常完成后才有 `OBSERVED` 结果。

## CLI

已有 `discover` 或 `mtb_explore` 生成并实际执行的只读任务时，直接使用其任务号。只有 `mtb_explore` 返回的计划还不够。以下示例假定已设置 `MTB_ROOT`，任务号与命名空间需换成自己的观察记录。

```sh
python -m mtb discovery-plan observe.example --archived
python -m mtb discovery-plan observe.example --namespace sample --limit 4
python -m mtb discovery-plan observe.example --namespace sample --limit 4 --scene 1
```

- 默认核对活动专服握手和目标能力。添加 `--archived` 可在没有心跳时按旧环境分析，不表示当前实例可执行。切换环境后应重新生成并核对。
- 第一条命令返回结构化清单。第二条显式选择一个曾观测到的命名空间。第三条只输出第一个场景，序号从 1 开始。每次生成分配新的请求号。需要重试同一请求时保存原始场景并查询其回执。
- `--namespace` 和 `--map` 可多次指定。后者只能使用来源 GT 表清单的精确名称，例如 `--map gt.recipe.sifter`。指定表名后才生成该表的 `gt.discover recipes`。不按表的所属模组筛选输出物品，避免遗漏其他命名空间的产物。
- 生成的单份场景可交给现有 `mtb_run`。本次没有新增 MCP 工具。已有 MCP 的下一页、坐标、机器字段和独立预期流程见 [SDK 指南](SDK.md)。

## Python

```python
from mtb import Bridge
from mtb.discovery_plan import discovery_plan

bridge = Bridge()
plan = discovery_plan(bridge, "observe.example", archived=True)
print(plan["budget"], plan["unavailable"])
for candidate in plan["scenarios"]:
    print(candidate["origin"], candidate["sha256"], candidate["scenario"]["requires"])
```

## 边界与核对

1. 来源必须是 `FINISHED / OBSERVED`，零断言。沿用 SDK 的场景摘要、会话、环境、角色、步骤和事件回执核查。只索引原版的 mods、blocks、items、recipes 和 GT 的 machines、maps。其他已核对的观察在 `unavailable` 标记 `NOT_INDEXED`。表格只保留受限标识符，不导出类名、材料详情或完整行。
2. 模组 ID、注册名冒号前缀、GT 机器方块域和表的 ownerMod 都可提示查询方向，大小写保留。模组 ID 未必就是物品注册域。未查到记录或未安装某适配器均不能证明机器不存在。
3. `pages` 记录来源步骤、分页和忽略行数。每类名称按字典序展示前 64 个，完整计数另列。可通过已核对的来源记录显式选取未显示的名称。首批默认选择前六个命名空间，超额列入 `SCENARIO_LIMIT`。若有后续页，用现有 `explore --source-task … --follow next:步骤号` 单独规划。GT 机器、表和产品的筛选差异见 [GT 文档](GT.md)。
4. 每次最多六份场景，每份最多五个白名单注册表读取，每步 1 至 8 条，整体最多返回 240 条，清单上限 192 KiB。每份场景至多 1200 刻和 90 秒，仍受目标端限额约束。优先只读服务端角色，不使用真实客户端。无可用动作或角色时 `scenarios` 为空，检查 `unavailable`。来源矛盾、非法选择、预算不足均会报错。
5. `source` 包含来源任务、会话、输入摘要和结果摘要。每项的 `origin.index` 是来源步骤当前页中从 0 开始的行号。场景摘要对规范化 JSON 计算，未附加执行结论。核对来自同一归档的记录无法独立证明业务正确性。
