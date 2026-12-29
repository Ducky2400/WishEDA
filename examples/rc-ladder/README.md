# 双级无缓冲 RC 低通板

这是自拟的端到端验证题。按 [需求](brief.json)、[功能规则](rules.json) 和 [逐脚预期](expected.json) 独立绘制，未使用预制绘图脚本。以下为本次 Codex 桌面会话在嘉立创 EDA 专业版 4.1.148 的单次记录，未开展跨模型对照。

## 设计与验算

J1.1 经 R1、R2 串联到 J2.1，C1 接中间节点，C2 接输出节点，两只电容另一端与两个接口的 2 脚共地。两侧都是信号接口。建议以低压小信号和高阻探头扫频。不能驱动功率负载。

- J1、J2 选 [C124375](https://www.lcsc.com/product-detail/C124375.html)，B-2100S02P-A110，2.54 mm 双针排针。
- R1、R2 选 [C21190](https://www.lcsc.com/product-detail/C21190.html)，0603WAF1001T5E，1 kΩ ±1%。
- C1、C2 选 [C14663](https://www.lcsc.com/product-detail/_YAGEO-_C14663.html)，CC0603KRX7R9BB104，100 nF ±10%，X7R。

理想电压源、空载时，H(s) = 1 / [1 + s(R1C1 + R1C2 + R2C2) + s²R1R2C1C2]。等值时令 x = 2πfRC，半功率点满足 x⁴ + 7x² = 1，标称 595.62 Hz。若电阻电容同取正偏差或同取负偏差，分别约 536 Hz 和 668 Hz。仅标称值满足 550 至 650 Hz，未保证全容差，未计偏压、温度、源阻抗及负载。输出直流增益标称为 1。

## 复核

在仓库根目录执行以下命令。实测时另按技能的 CLI 说明在独立副本执行 check.py schematic 和 board，传同一预期及实际会话、工程标识。

```powershell
python .agents/skills/wisheda/scripts/review.py examples/rc-ladder/brief.json
python .agents/skills/wisheda/scripts/check.py pins examples/rc-ladder/expected.json
```

- 最初使用了框外坐标。平移后须重新确认导线网名与标签坐标，另按工程库恢复电容 Name 的值表达式并显示。重开后的原生 PNG 确认电容值和网络标签在框内。
- 实测单板单页，6 个器件，12 个逻辑引脚。板框 1020 × 360 mil，顶层 10 段直线，0 过孔。重开后两侧严格 DRC 通过，零飞线、零预期差异、零板图网表差异。可读性与布线复查均未提示问题。
- 离线反例只修改预期表副本，将 C1.1 从 MID 改到 VOUT，使用原规则和需求，pins 退出 1，出现 open_path 和 shorted_signals。未在真实工程注入故障。
- 原生 format validate 严格检查报原理图 6 项、PCB 77 项错误，未解决。未完成独立制造文件检查、器件手册全项核验、焊接或实物扫频。仅用于设计流程验证。
