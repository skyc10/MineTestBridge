# 蓝图逐层差异图

在本机运行 [spatial.py](../tools/spatial.py) 读取已结束任务的场景和终态摘要。工具只读 `blueprint.verify` 的服务端核验结果，生成单文件 HTML。无需游戏进程、客户端、Qz 或 Web 服务。

```powershell
python -B tools/spatial.py runtime/example/mtb/runs/blueprint-small.rotation --step strict --out build/strict.html
python -B tools/spatial.py runtime/example/mtb/runs/blueprint-small.metadata --step scan --outline --out build/state.html
```

示例路径需替换为实际归档，使用 `--fresh` 时按真实任务号定位。输出目录应已存在，文件必须在交换目录外且尚未创建。退出码 0 代表视图写入成功，2 表示输入或输出错误。页面保留原任务结论。它不运行断言或自动改判。

## 交互和结果

- 打开 HTML，使用滑块或上下层按钮切换世界 Y。向右为 +X，向下为 +Z。移动指针可读世界 XYZ，点击差异列表项可跳转到相应层。
- [公开小样](../scenarios/blueprint/small.json) 的 `strict` 按净空要求检查镜像并旋转的场地，预期在 [736,80,737] 显示多余石头。`clean` 是移除测试标记后的另一轮扫描。请分别生成页面。
- [颜色故障](../scenarios/blueprint/wrong-state.json) 的 `scan` 应在 [753,80,752] 显示错块，玻璃 metadata 从预期 3 变为实测 4。即使任务 PASS，故障注入阶段仍应显示该差异。
- 颜色和文字分别表示缺块、错块、多余、保留格变化、全域基线变化和未加载。未加载表示状态未知，不能算缺块。保留格按 `plan_only`、`plan_and_baseline`、`clearance` 或 `unchanged` 区分解释，详见[原生蓝图](Blueprint.md)。
- 页首数值取自完整扫描计数。明细只显示这次回执的 `offset` 起最多 64 条。无标记的位置未必匹配。不能把不同时间的多轮分页扫描拼成一次原子快照。

## 数据边界

SDK 校验场景摘要与任务身份，工具从场景重算锚点、镜像和旋转，核对范围、扫描量、计数、分页长度及每条局部坐标与世界坐标的对应关系。预期和实际材料来自原始核验回执。视图不核实预期来源、世界文件、逐格日志或独立模型准确性。正式验收仍需独立预期和[矩阵审计](Blueprint.md)。不支持通用 `world.scan` 和缺少核验结果的中断步骤。

默认省略原始计划、整张材料表、玩家、实例、完整日志和文件路径。页面仍包含步骤标识、坐标、差异材料和建筑尺寸。可选 `--outline` 会把计划实体占用图嵌入页面，蓝灰色表示计划实体位置。该选项会暴露私有建筑形状，即使没有材料名也能还原轮廓。相关页面仅保存在本机私有目录，不提交或发布。

合成归档自检可运行 `python -B -m unittest discover -s tests/ops -p test_spatial.py -v`。
