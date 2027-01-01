---
name: wisheda
description: 在嘉立创 EDA 专业版把自然语言硬件需求变成可编辑工程，或审查、改版已有原理图和 PCB。适用于方案选型、功能与电源核对、布局布线、局部优化、工程复验和交付审查。
---

# WishEDA 硬件设计

先确定用户要做的决定、允许改动的范围和交付版本。只读当前阶段需要的章节，简单任务用对话记录。完整设计自主推进，缺条件只暂停依赖它的步骤。先查资料，集中询问会改变方案的缺项。

## 从哪里开始

跨阶段整板可用[项目跟踪](references/project.md)复用需求、关键件工况和同版证据。先定外形、插拔和装配，再[试排与约束复查](references/limits.md)。单项任务沿用下表。

- **新设计**　按下表从需求开始。建议值标明依据，不能替用户锁定。
- **只读审查**　从用户点名的问题和[阶段验收](references/engineering.md#阶段验收)开始。按现有材料取证，不补造预期。只有图像时不推断网表、DRC 或锁定状态。
- **改版或继续**　核对实际版本、允许改动和保护对象。沿用旧报告前可[离线比对](references/verification.md#改版前核实旧报告)。先复现问题，在可恢复副本修改，再按原条件复测。
- **局部布线**　先排除布局根因，再按[选区与回退](references/local-route.md)保护关键网络。局部改善与整板验收分列。

动 EDA 前读 [CLI 边界](references/cli.md)，核对路径、会话、工程和目标文档 UUID。新工程用独立无界面会话。超时或重复失败先回读现场。禁止放宽规则消除告警。记录版本、依据、改动和[复测结果](references/engineering.md#问题整改与改版)。命令相对技能目录，Python 3.10+。

## 做完一步，核对再继续

| 当前工作 | 进入下一步前 |
|---|---|
| [需求与架构](references/design.md) | 从使用和误接场景核对接口、电源、结构与验收条件。运行 `python scripts/review.py brief.json`，改版加 `--base original.json`，解决遗漏和锁定冲突 |
| 选型与[功能规则](references/design-rules.md) | 按手册核算最坏工况、核实引脚和封装。先定规则，独立冻结预期脚表。运行 `python scripts/check.py pins expected.json`。禁止按预期表绘图或从实测倒推预期 |
| [原理图](references/schematic.md) | [空白起步](references/first-sheet.md)时先画一个模块并读回。整页审图，沿电源和主链反查，运行 [schematic](references/cli.md#按阶段审查) |
| [转板与布局](references/pcb.md) | 查封装焊盘、板框、工艺和插拔方向。用[实际几何](references/geometry.md)核对[试排](references/floorplan.md)。关键回路受阻先改布局 |
| [布线](references/pcb.md#走线) | 先布关键网络，重铺后逐层查回流、间距和飞线，复核[走线质量](references/routing.md)，运行 [board](references/cli.md#按阶段审查) |
| [交付复验](references/verification.md) | 保存重开，按[工程标准](references/engineering.md)核对本版证据。交付可编辑入口、主要视图和未决项。仅在需要时查[制造与首板](references/delivery.md) |

`check.py` 可加 `--report 新文件.json` 保留明细，只读摘要定位。退出 2 查输入或会话，1 按 next 退回问题源头，0 仍查未执行的规则、人工项和延后项。试排的 review 待看图，复验的 review 待工程复审。DRC 不能证明可制造或实物合格。
