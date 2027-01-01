# 板级工程跟踪（可选）

已有单项工作仍用原命令。跨阶段项目把 project.json 放在 brief.json 旁，独立于原生工程目录。约束及锁定项只在 brief 维护。每版单独目录，评审记录写明版本、来源、结论和未决项，未闭环的条目不登记。以仓库根目录为起点运行：

```
python .agents/skills/wisheda/scripts/project.py examples/power-path/project.json
```

示例有意缺项，退出 1。revision 为版本，parts 用位号列出关键件，含外置件。candidate 候选，placeholder 占位，rejected 淘汰，verified 已核资料，qualified 满足工况。后两者记录 model、source（手册版本与页码）、pinout、package，合格件还需 basis 说明选用依据。可用 limits 对照 brief 同名同单位最坏值，如 `"limits":{"charge_mA":[0,100]}`。工具检查记录和闭区间，不代查原厂资料。

reviews 以 requirements、architecture、parts、assembly、schematic、placement、routing、delivery 为键，值为本版非空评审文件路径。依次记录使用与误接、电源预算与引脚、选型核实、整机试装规划、原理图审图、布局、关键网络及制造交付。早期优先补 next，后续缺项允许探索，缺项不代表禁止独立工作。文件存在不能证明结论有效，改版须重审。

加 --base 旧版brief路径 检查锁定项。加 --run 原始复验目录 时同时填写 source（入口）、pcb（UUID）、inputs（expected、rules 与实际使用的 ports、blocks、paths 文件）。相对路径以 project.json 所在目录为准。复用 verify.py board --compare 检查保存的工程、输入和证据，必须绑定同一 brief 和规则。保留原报告的人工项、格式阻断和缺项。退出 2 为输入错误，0 仅供工程复核，不能自动生产放行。
