---
name: wisheda
description: 在嘉立创 EDA 专业版把自然语言硬件需求变成可编辑工程，或审查、改版已有原理图和 PCB。适用于方案选型、功能与电源核对、布局布线、局部优化、工程复验和交付审查。
---

# WishEDA 硬件设计

先确定用户这次要做的决定和交付范围。只做咨询、审查或某一阶段时，到该范围结束。完整设计按依赖顺序推进，无须逐阶段等用户确认。Agent 对方案和验收负责，辅助工具只处理声明过的规则与几何。工作量随风险调整，简单问题在对话中记录即可。

## 选择入口

- **新设计**　从使用场景和验收条件开始。先查已有资料，集中询问确实会改变方案的缺项。建议值标明依据，不自动锁成用户需求。
- **已有工程审查**　只读取证。先查用户点名的问题，再按[工程验收标准](references/engineering.md)查会导致无法使用、接错或返板的风险。只有导出资料时，先对照版本与视图，用已有几何和接口定义[复算朝向](references/pcb.md#直板边侧插检查)。不要为取得通过而补造需求和预期。报告发现时给出位置、影响、证据和修复后如何复查。
- **改版或继续**　读上次记录并核对实际版本。标出允许变化的对象、必须保持的对象和本次成功条件。在可恢复副本工作，先复现旧问题，再按同一条件比较。未经授权不扩大为整板重画。
- **局部布线**　先排除结构或布局根因。按[选区与多候选回退](references/local-route.md)保护关键网络。局部改善和整板验收分别给结论。

选型、画图、改版或审核前读[工程验收标准](references/engineering.md)。动 EDA 前读 [CLI 边界](references/cli.md)，核对路径、会话、工程与目标文档 UUID。新工程用独立无界面会话。操作优先用原生能力。脚本命令相对技能目录，使用 Python 3.10+。

## 按阶段工作

| 阶段 | 要做的决定 | 最少证据与退回点 |
|---|---|---|
| 需求和结构 | 谁使用，怎么供电、接线、安装、调试，什么算成功 | 按下文记录原话与约束。先确定安装面、接口观察方向、板边和外接模块占位，影响决策的条件不明时保留候选 |
| 方案与选型 | 每个功能能否到达负载，各工况是否有余量 | 按[设计输入与选型](references/design.md)列接口、状态及计算。按[功能规则](references/design-rules.md)写 rules.json，再独立写 expected.json。运行 `python scripts/check.py pins expected.json`，冲突退回方案 |
| 原理图 | 能否按图解释工作过程、定位故障 | 从[全页分区](references/schematic.md)开始，先画一块并读回。空白工程用[原生操作](references/first-sheet.md)。完成后对照冻结预期、关键路径和导出图，运行 [schematic](references/cli.md#按阶段审查) |
| 布局 | 能否装配、操作并布通关键回路 | 先查[接口与板框](references/pcb.md#接口与整体布局)，按[实际几何](references/geometry.md)做[多方案试排与看图择优](references/floorplan.md)。原生落位后复验，间距冲突、接口朝内或通道受阻先调整布局 |
| 布线 | 供电、信号和回流能否同时成立 | 关键网络先行，重铺后看铜层和[布线质量](references/routing.md)。逐条处理断线、支线、换层和回流。整板完成后运行 [board](references/cli.md#按阶段审查) |
| 交付 | 哪个版本通过了哪些条件 | 保存、重开并按[同一版本复验](references/verification.md)核实原理图、布局或整板。分列文件格式、制造输出和未做的实物试验。交付可编辑工程、主要视图和未解决项 |

推挽比较器按需补做[反馈与翻转点验算](references/design-rules.md#推挽比较器的补充验算)。每轮保留目标、输入版本、改动、实测、风险和下一步。未通过时只暂停依赖该条件的步骤，其他已授权工作照常推进。重复故障先回读现场，不盲目重试。

## 看懂工具结果

- `check.py` 退出 0 仅代表本阶段自动检查通过。design 为 null 时功能未查。复核 manual、空的 coverage 类别和本阶段仍未测的 deferred。退出 1 先查 next、design.stages 中的 failures 及 report.blockers。退出 2 先修输入或会话。
- `placement_trial.py` 的 review 是待看图候选。`verify.py` 的 review 是待工程复审。两者都不是投板许可。格式、制造、实物和用户体验不得从 DRC 推断。各专项工具的退出码按对应指南判读。

## 记录需求

- `wish` 保留本轮用户原话。改版的 `constraints` 是完整合并后的清单，不是仅含新增项的补丁。
- 用稳定、含单位的键表示可检查的条件，例如 `board.max_width_mm`、`power.load_ma`、`J1.x_mm`。值为一个数、文本、布尔值或 null。坐标和尺寸拆成单独字段，保留相同坐标系。
- 对影响选型或结构、但缺少依据的参数填 null。例如稳压板缺少持续负载电流，先确认负载。建议值单独说明，不当成用户已确认值。优先询问会改变方案的问题。
- `locked` 只列出用户要求在改版中保持不变的键，保留基线中的锁定项。上限与实际尺寸要分开记录。若用户提出解锁，先列出影响，单独确认新基线。

```json
{
  "wish": "USB-C 供电，输出 3.3 V，板宽上限保持 25 mm。",
  "constraints": {"power.input":"USB-C","power.output_v":3.3,"power.load_ma":null,"board.max_width_mm":25},
  "locked": ["board.max_width_mm"]
}
```

运行 `python scripts/review.py brief.json`，改版另存完整清单并追加 `--base original.json`。退出 1 核对 pending、锁定冲突及遗漏项，退出 2 修正输入。即使退出 0 也要复核 changed 和原话。仅对用户明确撤销的非锁定项使用 [--retire](references/design-rules.md)。

新设计将 brief.json、rules.json 和 expected.json 放在同一目录。预期表形如 `[["J1","1","VIN"],["J1","2","GND"]]`，每行三个字符串，有意悬空写空网名。绘图计划与验收表独立，不能把预期表当绘图输入或从实测倒推预期。
