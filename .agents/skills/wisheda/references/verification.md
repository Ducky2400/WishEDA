# 同一版本的重开复验

适合交付前、阶段复核或复现疑点。在迭代中直接用 [check.py](cli.md#按阶段审查) 和本阶段的专项工具。只做咨询、读图或局部检查时不必收集整套材料。缺少独立预期时先保留实测事实，按原始需求和手册核实关键端点，不用当前网表制作通过依据。

## 执行

从技能目录运行。先按 [CLI 边界](cli.md) 核对本机和工程。等待保存同步，确认磁盘入口和目标板。仅支持独立文件夹中的单入口 .eprj3、单板单页、唯一位号、显式网名。脚本会完整复制该目录，禁止用含无关文件的上级目录。输出目录在源工程外，必须是新路径。不要将其整体公开，内含工程和核查资料。

```powershell
# 只验原理图。$entry 是 .eprj3 文件，$pins 是冻结的 expected.json。
python scripts/verify.py schematic --source $entry --expected $pins --out $newRun --blocks blocks.json --paths paths.json
```

```powershell
# 试排时用 placement。完成布线后另起目录改用 board。$pcb 是目标 PCB UUID。
python scripts/verify.py placement --source $entry --expected $pins --out $newRun --pcb $pcb --ports ports.json --blocks blocks.json --paths paths.json
```

- 默认随预期表查找 rules.json 和 brief.json，可用 `--rules`、`--brief` 成对指定。规则未执行时功能验收不完整。已知同源的预期只能用于一致性比较，记录这一限制。
- [blocks.json 和 paths.json](schematic.md#可读性复查) 分别核对全页分区和指定的局部可见路径。后者与 rules.json 中的跨器件功能路径格式不同。[ports.json](pcb.md#直板边侧插检查) 是板边接口定义，冻结在 inputs/ports.json。复算结果另存 ports-report.json，不能反过来当作接口定义。这三项可独立省略，工具不会从位号猜测，遗漏的检查必须另行复核或说明不适用。
- 工具冻结输入，打开新的离线副本会话，核对身份，调用实际审核与图像导出，关闭后检查格式、源目录和副本哈希。不中途改图，不替你重铺铜。仅适用于已保存的版本。环境不支持时按各阶段指南逐项复核并列出缺项。

## 改版前核实旧报告

只有打算沿用既有记录时才查。保留原阶段、当前工程及当前输入参数，把 `--out 新目录` 换为 `--compare 旧运行目录`。离线只读，不启动 EDA。

```powershell
python scripts/verify.py board --source $entry --expected $pins --pcb $pcb --ports ports.json --compare $oldRun
```

工程、范围或输入有变时返回 `stale`（1），按 changed 追查影响并重新复验。相同时保留原状态和退出码，原来的失败、缺项和人工项仍有效。旧版缺少 evidence 清单、存档被改动或文件无法读取时返回 invalid（2）。这是本机文件比对，不校验未保存修改、外部库或工具版本，也不能替代新一轮测量。复验目录以外保存整改笔记。

## 判读

运行 verify.py 后先读 summary.json。退出 2 或没有此文件时，本次自动复验不完整。检查会话与输入，输出目录仅供诊断。退出 1 表示 blocked 或 incomplete。退出 0 的 review 表示进入工程师复审，仍需看图和处理人工项。

只读审查已有材料时，不要求对方先运行脚本。即使没有汇总报告，一项可核实的硬约束冲突也足以否决对应版本。指出证据、适用版本和不确定性。已有材料未见问题时，缺少的检查仍记未验证。

| 字段 | 处理 |
|---|---|
| stageBlockers | 查 audit.json 中的设计失败、严格 DRC、重叠、意图与板图差异，查 ports-report.json 的方向和距离。即使电气通过，接口朝内也要退回布局 |
| formatBlockers | 查 formats.json 的严格错误及省略数，单独阻止声明文件校验通过。保留原始文件和诊断，区分源文件、库数据及工具版本问题，不擅自补写默认值 |
| missing | 缺失规则、读回不完整或偏移未核。补齐证据后重跑。不能据此认定电路有故障 |
| review | 逐项给出结论与依据，包括预期来源、封装、NC、约束、功能覆盖、图像、机械和回流。未检查接口时对照全板清单逐个补查 |
| later | 记录交给下一阶段的条件。只有 placement 在未读到直线和过孔、且无其他 PCB 违规时可暂缓纯未布线连接问题及飞线。另查弧线和覆铜等未覆盖对象。pcbStrict、ratlines 和 audit.json 仍保留原值。板级复验必须重新测量 |
| manufacturing、physical | 脚本不验收制造包、不做实物试验。只有实际取得独立证据才能单独更新交付说明 |

从 drawing.json 找到提示位置，打开 sheet.png 看整页和局部。审板另看 geometry.json、exports.json 列出的原生 PDF，以及实际板图、关键网络与铜层。board 还有 routing.json，按真实工艺复核，提示数量不等于缺陷数量。manifest.json 中的 project 与 inputs 分别绑定本次工程和输入文件。若后续修改或不同运行结果矛盾，先查版本、规则、客户端和保存状态，在新目录重验。不得拼接多个版本的最佳结果。
