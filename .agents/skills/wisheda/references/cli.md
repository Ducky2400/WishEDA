# 嘉立创 EDA 执行边界

参考[官方 CLI 指南](https://prodocs.lceda.cn/cn/api/guide/cli.html)与[官方 Skill 研究版本](https://github.com/easyeda/easyeda-cli-skill/tree/0bbcd31e0903db6b4ca2db35129d8a68fea27bb0)。官方 Skill 负责客户端探测、调用方式和版本差异。WishEDA 负责设计意图与验收，不复制官方代码。只查本机需要的 API。

1. 用 `lceda-pro doctor` 核对 connected、versionMatch 和 resultChannel。断开时可在授权的离线副本上用 `lceda-pro open --headless --mode offline --path <入口>` 启动独立会话，再核对。用 session list 匹配路径，记录运行时版本和模式，复用会话。只关闭自己创建的会话。
2. 用 `lceda-pro doc api --class-name PCB_Drc --method-name check` 这类命令核对实际签名。invoke 外层 ok 只证明代码执行完成。PowerShell 通过管道捕获输出，长代码用 --code-file。
3. 改工程树等 dmt_Project.waitForReady，画布操作先打开、激活并等待目标文档，核对 UUID。原理图 Source 写入检查内层 ok，落盘等 sch_SourceDocument.waitForPersistReady，激活原理图后等 sch_Document.waitForAllDocsConsistent 再读网表或 DRC。
4. 导入和保存后查位号、焊盘与磁盘。超时可能仍在执行，先查状态，禁止盲目重试。只在无未保存修改的独立副本上重开复核。

只读核查用 `invoke --session <会话> --code-file <技能目录>/scripts/audit.js --args <JSON>`，JSON 对象的 project 字段传入已独立核对的工程 UUID。检查返回值 value.checksPassed 和 differences。脚本会切换文档，不写图元、不保存。限定单板单页、统一网络名、所有器件均转 PCB 的工程。它只能发现两侧不一致，无法证明两侧一致的错误连接符合设计意图。
