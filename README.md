# WishEDA

让 AI Agent 把一句硬件需求逐步变成可编辑的嘉立创 EDA 工程，并在改版时保留已经确认的约束。

整板项目可用[阶段跟踪](.agents/skills/wisheda/references/project.md)管理关键件工况、结构方案和复验缺项，再按[布局与布线约束](.agents/skills/wisheda/references/limits.md)搜索试排、检查插拔空间、保护关键网络。原有单项命令可以独立使用。

> 做一台放在桌上的温湿度监测器，用 USB-C 供电，带 OLED 和 Wi-Fi，板子不超过 60 × 40 mm，单板物料预算 50 元。

第一轮对话要区分哪些条件已经确定、哪些参数会改变设计。例如，50 元是否包含显示屏、按多少套采购，都会影响选型。后续如果要求加蜂鸣器，Agent 还需要记得哪些安装孔和接口不能移动。

## 设计思路

阅读 [工程设计与放行条件](.agents/skills/wisheda/references/engineering.md) 和 [官方 CLI 使用边界](.agents/skills/wisheda/references/cli.md)。这是 Agent 的操作规范，自动化覆盖范围见下面的实测说明。

- **Agent Skill** 负责理解需求、提问、规划和解释取舍。项目通过现有 Agent 宿主接入模型。
- **辅助工具** 负责可以精确核对的工作，包括约束比较、器件与引脚核对、几何计算和检查结果汇总。
- **嘉立创 EDA 专业版** 通过[官方 CLI](https://prodocs.lceda.cn/cn/api/guide/cli.html)读写工程。用保存后重开的工程复核网表、布局与布线，并记录与需求的差异。

## 从使用场景到交付

从 [Skill 入口](.agents/skills/wisheda/SKILL.md) 选择新设计、只读审查、改版或局部布线，按需查当前阶段。沿用已有约束键跟踪来源和验收条件。按[阶段验收与整改](.agents/skills/wisheda/references/engineering.md)复核功能和装配。需要投板时再查[制造与首板](.agents/skills/wisheda/references/delivery.md)。

迭代时可给 check.py 加 `--report 新文件.json` 存完整结果并只打印摘要。改版后用 [verify.py 的 --compare](.agents/skills/wisheda/references/verification.md#改版前核实旧报告) 离线检查旧报告是否仍对应当前工程和输入，不能代替新一轮工程复验。

交付前按[同一版本的重开复验](.agents/skills/wisheda/references/verification.md)收集自动检查、图像和人工复核项。支持单板单页文件夹式工程。运行目录包含完整副本，仅本地使用。

| 模式 | 核实内容 | 不能据此宣称 |
|---|---|---|
| `schematic` | 预期脚表、功能规则、原理图 DRC、重叠、可读性与格式 | PCB 已验收 |
| `placement` | 增查板图一致性、已声明的接口、原生间距和装配图 | 飞线为零、插拔净空合格 |
| `board` | 增查完整 PCB DRC、飞线及走线质量提示 | 制造文件和实物已验证 |

目录中的 summary.json 给出阶段阻塞、格式错误、缺失证据、人工复核和后续检查。即使退出 0 仍需完成工程复审。离线试验 `python -m unittest discover -s tests -p test_verify.py` 可重现零飞线但接口朝内、间距失败、规则缺失等判例。

## 先试一次需求核对

在仓库根目录运行下列命令。只需 Python 3.10+，无需模型密钥或 EDA。使用支持项目技能的 Agent 时，可从仓库根目录打开项目，调用 [$wisheda](.agents/skills/wisheda/SKILL.md) 整理需求。其他宿主可以直接读取该文件。

```powershell
$review = ".agents/skills/wisheda/scripts/review.py"
python $review examples/brief/initial.json
python $review examples/brief/confirmed.json --base examples/brief/initial.json
python $review examples/brief/conflict.json --base examples/brief/confirmed.json
```

| 输入 | 预期结果 | 退出码 |
| --- | --- | --- |
| 初次提出稳压板需求 | `pending` 列出待确认的负载电流 `power.load_ma` | 1 |
| 确认持续负载为 100 mA | 待确认项和冲突均为空 | 0 |
| 提议把已锁定的板宽上限从 25 改到 30 mm | `conflicts` 将 `board.max_width_mm` 标为 `changed` | 1 |

第一和第三条命令有意演示拦截。输入格式错误时退出码为 2。可用 `python -m unittest discover -s tests -v` 运行离线回归测试。

工具检查显式待确认值、锁定冲突和基线遗漏项。改版还要核对值、新增约束、新锁和可选 sources 出处的变化。已经明确撤销的非锁定项用 `--retire 需求键` 记录。首次需求漏记仍须对照原话审查。以上样例使用手写 JSON，不代表模型实测或 EDA 制板结果。

## 从空白工程起步

[第一版原理图操作指南](.agents/skills/wisheda/references/first-sheet.md)提供独立的原生 API 片段，覆盖建工程、筛选库器件、放置、接线、注释和中断恢复。单板单页实测与限制见[分压器操作记录](examples/divider/README.md#原生操作片段实测)。离线运行 `node --test tests/first-sheet.test.js` 可用模拟编辑器直接测试文档中的操作片段。

## 先验证功能路径、电源与上限

在仓库根目录运行 `python .agents/skills/wisheda/scripts/check.py pins examples/power-path/expected.json`。脚本自动读取同目录 rules.json 与 brief.json。该例只演示两路电源的逻辑子图，板框检查推迟到 board。把整个示例复制到临时目录，将第二条通路的 forward 改为 both 再查，会报告从第一路经两只器件到第二路的 power_path。删去所有通路则报告两个 unpowered。

[规则指南](.agents/skills/wisheda/references/design-rules.md)解释分段信号、独立输入和板框测量。分压器和 USB 转串口也提供了事后编写的回归规则。对新工程应先从需求和手册制定规则。启用规则时 report.edaChecksPassed 保留原 EDA 结果，report.checksPassed 还要求设计规则通过。人工复核项另列。旧项目 design 为 null，不能据此判断功能成立。

## 从查表到工程复验

在仓库根目录运行 `python .agents/skills/wisheda/scripts/check.py pins examples/usb-uart/expected.json`。无需打开 EDA，预期列出 14 个器件、56 个逻辑脚、4 个空网络脚和 0 个单脚网络。单脚网络只是复核提示。这个阶段仅能发现违反已声明关系的错误，整组网络同时改名可能保留连接关系。

已有单板单页工程时，按[审核命令](.agents/skills/wisheda/references/cli.md#按阶段审查)运行 check.py 的 schematic 或 board。入口要求提供预期表，独立性由设计者核实。退出码 0 为该阶段自动检查通过，1 为存在阻塞项，2 为没有有效审核结果。工具会切换文档，不绘图。

跨模型复测可使用[独立任务与评分规则](tests/model-trial.md)。自动化测试结果与模型完成率分开报告。

## 检查已布线的 PCB

按[布线质量复查](.agents/skills/wisheda/references/routing.md)读取独立副本，运行 `python .agents/skills/wisheda/scripts/routing.py --session $session --project $project --pcb $pcb`。报告分开列出孔到焊盘间距、近孔分支、折角、短线、矩形焊盘出线、相邻过孔和丝印候选问题。此项为独立只读审查，未集成到 board 的电气通过标志。退出 1 需要复查，不直接作为板厂违规结论。

未指定局部区域时可[从整板自主选区](.agents/skills/wisheda/references/local-route.md#从整板自主选区)。hotspots.py 只读聚类，沿同层等宽线段提取保护端点，预演有改善的起始路径并输出计划。保护网络由 Agent 从本项目约束识别。

按[局部布线试改](.agents/skills/wisheda/references/local-route.md)由 Agent 针对实际板图提出单网路径。[多候选择优](.agents/skills/wisheda/references/local-route.md#多候选择优)用 route_choices.py 生成折线和孔位变化，按提示、线长、段数、出线位置和孔位排序，默认实测前两名。local_route.py 仅写隔离副本，比较全板提示和目标网线长，保存重开后复核电气及改动范围，失败时输出逐文件核对的原始副本。

## 原理图实测案例

[USB-C 转 UART 自主设计](examples/usb-uart/README.md) 在空工程中由 Agent 按实际符号几何完成，未调用预制绘图脚本。预期表先于绘图提交。重开后核对了 14 个器件和 56 个逻辑引脚，副本实验检出 Type-C 单侧数据线反接。后续在独立副本中完成[双层 PCB 实验](examples/usb-uart/pcb.md)，重开后严格 DRC 通过、零飞线。严格文件格式未通过，未打样。

[分压测量板与反接实验](examples/divider/README.md) 从用户需求计算电阻容差边界，先写目标引脚表，再通过 CLI 放置器件和接线。输出端反接后，EDA 严格 DRC 仍通过，WishEDA 检出了两个错脚。案例附复现步骤、限制和文件格式诊断。

## 目标验收表

当前支持需求清单核对、独立路径与供电规则、单板单页网表和板框测量。下表描述计划验证的结果，尚未完成端到端验证。

| 场景 | 用户输入 | 通过条件 |
| --- | --- | --- |
| 供电板 | USB-C 输入，3.3 V 输出，带指示灯 | 明确负载后完成选型，逐引脚核对原理图和 PCB，检查尺寸、飞线及 DRC，导出 BOM、坐标和 Gerber |
| 开发板 | STM32 最小系统，带 USB 转串口和 SWD | 检查供电、复位、启动、时钟与下载接口，给出关键布局约束和可编辑工程 |
| 环境监测器 | 上述桌面设备，再追加蜂鸣器并保留已锁定接口和孔位 | 对比改版前后器件、网络和机械位置，报告预算变化。无法同时满足约束时指出冲突，不覆盖原件 |

每个案例都应提供输入、命令、预期结果和实际证据。模型验证需记录厂商、模型版本、宿主和对应提交。电气规则、文件格式、可制造性和实物测试分别报告。

## 在已有工程副本上核查

按 [CLI 使用边界](.agents/skills/wisheda/references/cli.md) 准备独立副本，核对会话路径和当前工程 UUID。运行 [audit.js](.agents/skills/wisheda/scripts/audit.js) 会激活图页和 PCB，不调用设计修改或保存接口。以下 Python 示例从仓库根目录执行，用实际 ID 替换占位符。

```python
import json, subprocess
session, project = "目标会话 ID", "已核对的工程 UUID"
raw = subprocess.check_output([
    "lceda-pro", "invoke", "--session", session,
    "--args", json.dumps({"project": project}),
    "--code-file", ".agents/skills/wisheda/scripts/audit.js", "--timeout", "90000"
])
result = json.loads(raw)
print(result)
if not result.get("ok") or result["value"]["checksPassed"] is not True:
    raise SystemExit(1)
```

本机 4.1.140 离线实测使用前期 LDO 练习副本。9 个器件完成重叠检查，两侧严格 DRC 通过，26 个唯一位号与脚号组合的网络一致，零飞线。重复编号的多个焊盘只算一个逻辑引脚。该调用未传 expected，仅验证两侧一致性。传入独立预期表的用法见上面的分压测量板案例。脚本不核验物理焊盘、文件格式或投板条件。该练习未作为参赛项目生成案例。

离线回归可用 Node.js 22+ 执行 `node --test tests/audit.test.js`，采用模拟编辑器响应，无需 EDA。

[嘉立创 EDA AI 驱动硬件开发工具生态热身赛](https://oshwhub.com/activities/ai-hardware-tool-ecosystem) · 拟参赛方向为 AI Agent 赛道的许愿式硬件开发。

#嘉立创EDA AI生态热身赛
