# 嘉立创 EDA 执行边界

参考[官方 CLI 指南](https://prodocs.lceda.cn/cn/api/guide/cli.html)与[官方 Skill 研究版本](https://github.com/easyeda/easyeda-cli-skill/tree/0bbcd31e0903db6b4ca2db35129d8a68fea27bb0)。官方 Skill 负责客户端探测、调用方式和版本差异。WishEDA 负责设计意图与验收，不复制官方代码。只查本机需要的 API。

1. 用 `lceda-pro doctor` 核对 connected、versionMatch 和 resultChannel。断开时可在授权的离线副本上用 `lceda-pro open --headless --mode offline --path <入口>` 启动独立会话，再核对。用 session list 匹配路径，记录运行时版本和模式，复用会话。只关闭自己创建的会话。
2. 用 `lceda-pro doc api --class-name PCB_Drc --method-name check` 这类命令核对实际签名。invoke 外层 ok 只证明代码执行完成。PowerShell 通过管道捕获输出，长代码用 --code-file。
3. 改工程树等 dmt_Project.waitForReady，画布操作先打开、激活并等待目标文档，核对 UUID。原理图 Source 写入检查内层 ok，落盘等 sch_SourceDocument.waitForPersistReady，激活原理图后等 sch_Document.waitForAllDocsConsistent 再读网表或 DRC。
4. 导入和保存后查位号、焊盘与磁盘。超时可能仍在执行，先查状态，禁止盲目重试。只在无未保存修改的独立副本上重开复核。

## 按阶段审查

用 `invoke --session <会话> --code-file <技能目录>/scripts/audit.js --args <JSON>`，JSON 对象的 project 字段传入已独立核对的工程 UUID。只支持单板单页、唯一位号和显式统一网络名。脚本会切换文档，不改图元、不保存。

- 画图前按需求与封装脚号独立写 expected 数组。每行三个字符串，依次为位号、脚号、网络名。例 `[["J1","1","VIN"],["J1","2","GND"]]`。有意悬空写空字符串，必须另查 NC 标志和依据。禁止从被测网表生成预期。
- 原理图阶段传 `scope="schematic"` 和完整 expected。只检查原理图。板级传 `scope="board"` 并提供同一预期，另核对 PCB 连通关系、严格 DRC 和飞线。板级要求所有器件均转 PCB。
- 检查 value.checksPassed 和 scope。intentDifferences 为预期与原理图差异，differences 为原理图与 PCB 差异。差异行中的 null 表示缺脚。默认板级兼容旧调用，省略 expected 时 intentDifferences 为 null，不能声称设计意图通过。脚号相同的焊盘、电阻值、封装、NC 标志和规则是否合理须另核。
