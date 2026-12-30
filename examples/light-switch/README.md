# 暗通光敏比较器

自拟的 WishEDA 独立有源电路试题。本次 Codex 桌面会话在嘉立创 EDA 专业版 4.1.148 中分阶段原生操作，未使用预制绘图脚本。接口和参数由测试设计者选定。仅供复验。

## 接线和工作条件

- J1 的 1 脚接稳压 3.3 V，2 脚接地。没有反接或过压保护。
- J2 跨接外部光敏电阻，1 脚为 VCC，2 脚为 SENSE。也可跨接电阻箱模拟，切勿把 2 脚当成地。未选定探头，不能承诺照度阈值。
- J3 的 1 脚为暗时高电平的推挽 OUT，2 脚为地。仅接同电源域高阻逻辑或高阻探头。没有继电器、功率负载驱动或隔离。光敏探头开路时也会输出高。

## 选型与计算

[TI TLV7011DBVR 数据手册](https://www.ti.com/lit/ds/symlink/tlv7011.pdf) 第 5 节 DBV 脚号依次为 OUT、VEE、IN+、IN−、VCC。按推挽输出设计。U1 选 [C702117](https://www.lcsc.com/product-detail/C702117.html)，库封装 TSOT-23-5，量产前对照 DBV 机械图复核焊盘。C1 为 C14663，100 nF X7R。三个双针排针均为 C124375。R1、R2、R4 为 C25804，10 kΩ ±1%。R3 为 C25803，100 kΩ ±1%。阻容均为 0603。

R1 上拉、R2 下拉、R3 从输出正反馈到同相端。反相端读光敏电阻与 R4 分压。理想输出到轨时，Vref = (VCC/R1 + Vout/R3)/(1/R1 + 1/R2 + 1/R3)，Vsense = VCC × R4/(RLDR + R4)。

| 变化 | 切换前 OUT | Vref | 光敏电阻翻转值 |
|---|---|---|---|
| 变暗 | 低 | 1.571 V | 11.00 kΩ |
| 变亮 | 高 | 1.729 V | 9.09 kΩ |

外部正反馈对应约 157 mV 迟滞。只计四只电阻独立 ±1% 和理想输出，变暗约 10.67 至 11.34 kΩ，变亮约 8.82 至 9.37 kΩ。R3 电流上界 3.3 V / 99 kΩ ≈ 33.4 µA，不含外接负载。未计内部迟滞、输入失调、温漂、输出摆幅、探头误差和线缆耦合。实测建议从 5 kΩ 增至 20 kΩ 再降回，记录两个方向跳变时的阻值、输出电平和抖动。

## 复验与局限

仓库根目录运行以下命令，先写规则再独立冻结预期。实际工程审核用相同预期，按技能说明运行 schematic 和 board 检查。

```powershell
python .agents/skills/wisheda/scripts/comparator.py examples/light-switch/analog.json examples/light-switch/expected.json
python .agents/skills/wisheda/scripts/review.py examples/light-switch/brief.json
python .agents/skills/wisheda/scripts/check.py pins examples/light-switch/expected.json
```

- 在预期表副本互换 U1.3、U1.4 的网名，保留原规则，pins 检出 sense 和 feedback 两条 open_path。未对原工程注入故障。
- 初次器件间距 2.8 mil 小于 3.9 mil，调整 C1。一次改线后虽 DRC 通过，但重开发现残线。清理残线、调整接地孔位置后重新保存重开。未放宽规则。
- 最终板框 1270 × 800 mil，顶层信号，底层地铜。9 个器件、21 个引脚，36 段直线和 4 个过孔。原理图与 PCB 严格 DRC 通过，零飞线，预期和板图网表差异均为零。原理图可读性、布线质量脚本无提示。
- 严格 format validate 仍报告原理图 6 项、PCB 77 项错误。未完成独立制造文件复核、打样和实物测量。单次案例不能代表弱模型独立完成率。
