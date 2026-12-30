---
name: wisheda
description: 根据自然语言需求在嘉立创 EDA 专业版选型、画原理图、布局布线，分阶段检查功能路径、电源拓扑、需求约束、引脚、DRC 和飞线。支持新板需求、约束检查、工程审查、PCB 布线热点定位、局部优化和失败回退。
---

# WishEDA 硬件设计

按用户目标选择入口，已有工程只读审查无需重建需求清单。每次只做当前阶段，记下目标、输入文件、最近一次检查和待解决项。恢复任务时先核对这些记录与实际工程。用户只要求某一阶段时，到该阶段结束。

## 新设计的最短路径

expected.json 每行是三个字符串组成的数组，外层再套数组，例如 `[["J1","1","VIN"],["J1","2","GND"]]`。有意悬空的网络名写 `""`。下列命令相对技能目录执行，文件名代表本项目的实际路径。用 Python 3.10+。先读本阶段对应的规范再操作。

| 当前任务 | 操作 | 继续条件 |
|---|---|---|
| 理解需求 | 按下文写 brief.json，运行 `python scripts/review.py brief.json` | 对照原话补遗漏，影响当前决策的参数已有依据 |
| 选型与引脚 | 先按[功能、电源与需求核对](references/design-rules.md)写 rules.json，再独立写 expected.json。与 brief.json 同目录，运行 `python scripts/check.py pins expected.json` | 核对端到端路径、供电状态和约束覆盖，再查单脚网络与 NC，保留基线 |
| 画原理图 | 按[图纸规划](references/schematic.md#图纸规划)先排全页，再完成一个功能块，读回引脚和图像再继续。全图做[可读性复查](references/schematic.md#可读性复查)，按[审核命令](references/cli.md#按阶段审查)运行 schematic | 整页能追踪主要功能链，预期、严格 DRC、重叠均通过，另查 NC、封装和值 |
| 画 PCB 或审板 | 先核对[接口与整体布局](references/pcb.md#接口与整体布局)。新布局或重排时[比较候选并看图择优](references/floorplan.md)。通过后先布受限网络，再做[布线质量复查](references/routing.md)，保存重开后运行 board | 接口反向、结构干涉或关键通道不可用时退回布局。分列板图差异、DRC、飞线、格式、机械、制造和实物状态 |
| 优化局部走线 | 未指定区域时[从整板自主选区](references/local-route.md#从整板自主选区)，核对保护端点和起始路径，再[多候选择优](references/local-route.md#多候选择优)并在独立副本复验 | 比较重开后的提示和线长，复核电气与设计检查，失败取已验证的回退副本 |

`check.py` 退出 0 只代表本阶段自动检查通过。若 design 为 null，说明没有执行功能规则。逐项处理 design.manual 和 design.stages 各阶段的 deferred，不能将自动通过当作投产结论。退出 1 时先看 `next`。pins 查 `design.stages` 内的 failures，schematic 和 board 另看 `report.blockers` 首项，修复后重跑当前阶段。退出 2 先修输入或会话。相同故障再次出现时，回读失败位置与上次改动，未找到新证据前不要重复写入。上游变更后重新检查受影响的下游。

## 按阶段查阅

1. 新设计或需求变化先按下文整理输入。只做需求分析时报告已知条件、缺项及冲突后结束。
2. 选型、画图、改版或审核前读 [工程规范](references/engineering.md)，对照对应阶段逐项保留证据。
   - 方案与器件选型读 [设计输入与选型](references/design.md) 和 [功能规则](references/design-rules.md)，形成接口表、最坏工况计算及独立预期引脚表。
   - 从空白工程起步或不确定 API 用法时，先读[第一版原理图的原生操作](references/first-sheet.md)。一次验证一个操作，失败先读回再恢复。
   - 绘制或复核原理图读 [原理图实施与审图](references/schematic.md)。按原理图范围检查设计意图后再转 PCB。
   - 布局、布线及审板读 [PCB 实施与复验](references/pcb.md)，从当前工程读取几何，保留重开后的审核结果。
   - 需要实际引脚坐标、焊盘或候选线段间距时，参考[原生几何读取与预检](references/geometry.md)。可选用只读示例或直接调用原生 API。
3. 操作嘉立创 EDA 前读 [CLI 边界](references/cli.md)。优先使用官方 CLI 和宿主工具。仅在需要精确计算或重复验证时使用辅助脚本。
4. 按任务实际完成范围交付。遇到阻塞标出受影响的条件与可继续部分，不将计划或模型判断当成实测结果。

先确认是新需求还是改版。改版时读原清单，另存候选版本，不覆盖原件。若只要求分析，可直接在对话中给出清单。

推挽电阻比较器另做[反馈与翻转点验算](references/design-rules.md#推挽比较器的补充验算)。工程交付前单列[文件格式诊断](references/cli.md#文件格式诊断)，不以电气通过替代。

## 记录需求

- `wish` 保留本轮用户原话。改版的 `constraints` 是完整合并后的清单，不是仅含新增项的补丁。
- 用稳定、含单位的键表示可检查的条件，例如 `board.max_width_mm`、`power.load_ma`、`J1.x_mm`。值为一个数、文本、布尔值或 null。坐标和尺寸拆成单独字段，保留相同坐标系。
- 对影响选型或结构、但缺少依据的参数填 null。例如稳压板缺少持续负载电流，先确认负载。建议值单独说明，不当成用户已确认值。优先询问会改变方案的问题。
- `locked` 只列出用户要求在改版中保持不变的键，保留基线中的锁定项。上限与实际尺寸要分开记录。若用户提出解锁，先列出影响，单独确认新基线。

示例清单：

```json
{
  "wish": "USB-C 供电，输出 3.3 V，板宽上限保持 25 mm。",
  "constraints": {
    "power.input": "USB-C",
    "power.output_v": 3.3,
    "power.load_ma": null,
    "board.max_width_mm": 25
  },
  "locked": ["board.max_width_mm"]
}
```

## 执行核对

在本技能目录用 Python 3.10+ 运行 `python scripts/review.py candidate.json`，改版追加 `--base original.json`。使用实际文件路径。脚本只读，输出 JSON。

- 退出码 0 表示清单中没有显式待确认值或锁定冲突。仍需根据用户原话核对遗漏，不能据此宣称电路有效。
- 退出码 1 表示有待确认项或冲突。列出相关键、原值与期望改动，优先解决冲突，再进入设计。
- 退出码 2 表示输入无效或无法读取，先修正输入。

上述脚本未执行器件选型、EDA 写入或 DRC。
