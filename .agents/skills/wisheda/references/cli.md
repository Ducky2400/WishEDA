# 嘉立创 EDA 执行边界

参考[官方 CLI 指南](https://prodocs.lceda.cn/cn/api/guide/cli.html)与[官方 Skill 研究版本](https://github.com/easyeda/easyeda-cli-skill/tree/0bbcd31e0903db6b4ca2db35129d8a68fea27bb0)。官方 Skill 负责客户端探测、调用方式和版本差异。WishEDA 负责设计意图与验收，不复制官方代码。只查本机需要的 API。

1. 用 `lceda-pro doctor` 核对 connected、versionMatch 和 resultChannel。断开时可在授权的离线副本上用 `lceda-pro open --headless --mode offline --path <入口>` 启动独立会话，再核对。用 session list 匹配路径，记录运行时版本和模式，复用会话。只关闭自己创建的会话。
2. 用 `lceda-pro doc api --class-name PCB_Drc --method-name check` 这类命令核对实际签名。invoke 外层 ok 只证明代码执行完成。PowerShell 通过管道捕获输出，长代码用 --code-file。
3. 改工程树等 dmt_Project.waitForReady，画布操作先打开、激活并等待目标文档，核对 UUID。原理图 Source 写入检查内层 ok，落盘等 sch_SourceDocument.waitForPersistReady，激活原理图后等 sch_Document.waitForAllDocsConsistent 再读网表或 DRC。
4. 导入和保存后查位号、焊盘与磁盘。超时可能仍在执行，先查状态，禁止盲目重试。只在无未保存修改的独立副本上重开复核。

## 交付副本

对已落盘的文件夹工程，优先按[同一版本的重开复验](verification.md)运行 verify.py。它会重新获取身份，对同一个副本调用下文检查、审图和导出。不要把单项退出 0、候选排名或编辑器截图当作交付结论。

## 文件格式诊断

从技能目录运行 `python scripts/format_report.py $schFile $pcbFile`，逐个传入已保存的原生源文件路径。输出按文档类型、图元、代码、字段和严重度分组，给出首个 fileLine 对应的 firstLine 和示例信息。omitted 非零时分组不完整，以 summary 总数为准。退出 0 表示所有文件严格通过，1 为存在严格错误，2 为诊断失败。复核 warning 和 info，尤其是无法验证的引用。按行回查嵌入库的 META 与编辑器版本，比较原始副本和结果。即使多工程重复出现也不能自动豁免或直接补写默认字段。

## 按阶段审查

迭代时给 check.py 追加 `--report 新文件.json`，在工程外已有目录保存完整结果，只打印数量、阻塞项和下一步。三个阶段通用，原有退出码不变，文件已存在则拒绝覆盖。先看 next，再从报告查对应差异、人工项与延后条件。摘要中的 checked 仅指规则已执行，未检查项不能算作通过。

check.py 自动查找预期表同目录的 rules.json 和 brief.json，也可显式成对指定 --rules 与 --brief。按[独立规则说明](design-rules.md)检查 design.stages。原生 audit.js 只提供 EDA 审核与可选读回证据，直接调用会跳过 Python 的规则判定。

推荐在技能目录运行下面的命令，避免手写 invoke 的 JSON 转义。只在已核对路径的独立会话中运行。先用 `lceda-pro session list` 找到会话，将对应 ID 赋给 `$session`。查询工程信息后比对工程名、路径和目标 UUID，不能把会话 ID 当工程 UUID。

```powershell
lceda-pro invoke --session $session --code 'return (await eda.dmt_Project.getCurrentProjectInfo()).uuid' | Out-String
# 把核对过的工程 UUID 赋给 $project。$pins 是绘图前保留的预期文件路径。
python scripts/check.py schematic $pins --session $session --project $project
$LASTEXITCODE
```

仅当 PCB 也已完成时，用 `python scripts/check.py board $pins --session $session --project $project`。重开后重新核对两个 ID。两条命令只审核当前会话，不代为保存或重开。没有独立预期时先说明缺失，不能从实测网络反推预期。

例如 `{"pin":["J1","B6"],"expected":"USB_DP","schematic":"USB_DM"}` 表示连接与预期冲突。先查连接器手册、封装脚号和实际导线端点，再判定哪一侧有误。若发现预期有误，记录依据并保留旧版，重新审查受影响的阶段。

### 底层接口与限制

用 `invoke --session <会话> --code-file <技能目录>/scripts/audit.js --args <JSON>`，JSON 对象的 project 字段传入已独立核对的工程 UUID。只支持单板单页、唯一位号和显式统一网络名。脚本会切换文档，不改图元、不保存。

- 画图前按需求与封装脚号独立写 expected 数组。每行三个字符串，依次为位号、脚号、网络名。例 `[["J1","1","VIN"],["J1","2","GND"]]`。有意悬空写空字符串，必须另查 NC 标志和依据。禁止从被测网表生成预期。
- 原理图阶段传 `scope="schematic"` 和完整 expected。只检查原理图。板级传 `scope="board"` 并提供同一预期，另核对 PCB 连通关系、严格 DRC 和飞线。板级要求所有器件均转 PCB。
- 检查 value.checksPassed 和 scope。intentDifferences 为预期与原理图差异，differences 为原理图与 PCB 差异。差异行中的 null 表示缺脚。默认板级兼容旧调用，省略 expected 时 intentDifferences 为 null，不能声称设计意图通过。脚号相同的焊盘、电阻值、封装、NC 标志和规则是否合理须另核。
