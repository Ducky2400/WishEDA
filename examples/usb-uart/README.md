# USB-C 转 3.3 V UART · 自主原理图实验

**结论**　本次在新建的嘉立创 EDA 专业版 4.1.140 工程中，Agent 完成了方案设计、系统库选型、原理图绘制、读图修正和保存后复验。严格原理图 DRC 通过，独立预期表无差异。严格文件格式检查未通过。本阶段仅验证原理图。后续见[独立副本的双层 PCB 实验](pcb.md)，尚未验证硬件功能。

## 怎样判断是否由 Skill 驱动

- 用户只提出 USB 转串口、无预制绘图脚本和严格工程规范。其余条件均为实验设计选择，见 [brief.json](brief.json) 的 design 前缀。宿主为 Codex，未记录可复核的具体模型版本，不计入多厂商兼容性验证。
- 先按手册、接口及库脚号编写 [expected.json](expected.json)，在提交 `757160b` 冻结。该表仅用于审核。画图时查询实际符号几何，在空白 A4 页放置器件，再根据读回的引脚坐标即时编写 CLI 调用，未加载旧图、坐标模板或旧绘图脚本。
- 审核使用此前的通用只读工具 [audit.js](../../.agents/skills/wisheda/scripts/audit.js)。[实测摘要](evidence.json) 已去掉会话、图页和图元标识。这个实验展示一次成功的自主设计，不能据此推断其他模型、器件库或电路的成功率。
- 复演时只把需求和 Skill 给绘图 Agent，先独立产出预期表。检查阶段再参考这里的预期和报告。若改变方案、位号或网络命名，先审阅新方案的映射，禁止由结果反推验收表。

## 设计边界

验证目标为室温桌面调试、USB 2.0 全速设备、115200 baud 8N1、短线三线 UART。假设板端 VBUS 4.75–5.25 V。无 PD、高压输入、隔离、硬件流控、自动下载、RS-232 电平转换或目标板供电。

| J2 | 从模块看 | 目标板 |
| --- | --- | --- |
| 1 · RX | 输入，经 R4 到 U1.7，R5 拉高空闲电平 | 3.3 V TX |
| 2 · TX | U1.6 输出，经 R3 到排针 | 3.3 V RX |
| 3 · GND | 公共参考地 | GND |

仅用于双方均已上电且共地的 3.3 V 逻辑。先接地，接通双方电源后再接信号，断电前先断信号。100 Ω 串阻不提供电平转换或掉电隔离。若需要任意上电顺序，须增加具有掉电高阻特性的缓冲方案并重验。

## 选型和引脚依据

| 位号 | 器件 / LCSC 料号 | 核查依据 |
| --- | --- | --- |
| J1 | TYPE-C-31-M-12 / C165948 | [连接器图纸第 2 页](https://www.hestore.hu/prod_getfile.php?id=21618#page=2) 与 [商城型号](https://www.lcsc.com/product-detail/C165948.html)。A6、B6 同接 USB_DP，A7、B7 同接 USB_DM。两组 VBUS 和 GND 都连接，SBU1/2 标 NC。无独立机壳地，外壳脚 1–4 接 GND，留待 EMC 验证 |
| R1、R2 | 0603WAF5101T5E / C23186 | CC1、CC2 分别接 5.1 kΩ ±1% 下拉，互不短接。参见 [USB Type-C R2.0 表 4-25](https://www.usb.org/sites/default/files/USB%20Type-C%20Spec%20R2.0%20-%20August%202019.pdf) 和 [TI CC 接法图 1-5](https://www.ti.com/lit/an/sdaa284/sdaa284.pdf#page=5) |
| D1 | ST USBLC6-2SC6 / C7519 | [DS4260 Rev 7，第 1–2 页](https://www.st.com/resource/en/datasheet/usblc6-2.pdf)，1/6 保护 D+，3/4 保护 D−，2 接地，5 接 VBUS。只覆盖数据线及器件自身钳位路径，未做 CC 专用保护或整机 ESD 认证 |
| U1 | WCH CH340N / C2977777，SOP-8 | [CH340 手册（一）3B，第 2–3、5–7 页](https://file.thegioiic.com/upload/documents/1734592196_WCH-Jiangsu-Qin-Heng-CH340N.pdf)。内置时钟和 USB 上拉，UD± 不加串阻。5 脚 VCC 和 8 脚 V3 同接 3V3，4 脚 RTS# 未使用并标 NC |
| U2 | AP2112K-3.3TRG1 / C51118，SOT25 | [DS39724 Rev 2-2，Pin Descriptions 与 3.3 V 电气表](https://live-final.oss-us-west-1.aliyuncs.com/432126/AP2112K3.3TRG1.pdf)。1 输入、2 地、3 EN 接 VBUS、4 NC、5 输出。独立稳压使 UART 使用 3.3 V 逻辑 |
| C1、C2 | CL10A225KO8NNNC / C23630 | 输入、输出各 [2.2 µF X5R 16 V](https://product.samsungsem.com/mlcc/CL10A225KO8NNN.do)，0603。按 ±10% 初始容差下限 1.98 µF，仍须核对偏压、温度与老化后的有效容值能否满足 1 µF 设计目标 |
| C3、C4 | CC0603KRX7R9BB104 / C14663 | 100 nF X7R，分别对应 U1.5 和 U1.8，PCB 阶段检查脚到电容和回流路径 |
| R3、R4、R5 | 0603WAF1000T5E / C22775 ×2，0603WAF4701T5E / C23162 ×1 | 100 Ω 仅串 UART 侧，4.7 kΩ 从 RXD 上拉至 3V3。电阻均为 0603 ±1% |
| J2 | 2.54-1*3P针 / C49257 | 1×3 直插，线序见上表。须在 PCB 和线束中明确 1 脚方向 |

已核对工程库与 BOM，尚未对每个被动件及排针完成厂家图纸签核。未估价或验证库存。

## 预算与待测条件

- CH340N 在 3.3 V、25 °C 表列工作电流最大 12 mA。R5 的额外低电平负载按 3.6 V / 4.653 kΩ 小于 0.78 mA。预留 20 mA 稳态稳压输出预算，不包括目标板。启动浪涌、挂起电流、枚举和热插拔待测。
- U1 供电范围 3.1–3.6 V。U2 在手册给定 4.3 V 输入、1–30 mA 输出条件下，3.3 V ±1.5% 对应 3.2505–3.3495 V。最低板端输入减去名义输出有 1.45 V 余量。按 5.25 V 输入、3.1 V 输出下界、20 mA 估算调整管耗散 43 mW；采用手册 184 °C/W 仅估算约 7.9 °C 温升，未含地脚电流和实际板热条件。不能将单一测试点视为全工况保证。
- 3.3 V 表列 RX 高低阈值为 1.9 V 与 0.8 V，TX 在指定负载下 VOH 至少 2.7 V、VOL 至多 0.5 V。按高阻目标、稳态线电流不超过 1 mA，100 Ω ±1% 串阻压降至多 0.101 V。目标 RX 需能识别 2.599 V 高和 0.601 V 低。目标 TX 若能在约 1 mA 下拉时保证 ≤0.4 V，模块 RX 低电平估算 ≤0.501 V；还需确认实际高电平、复位弱驱动、线容和边沿。未针对具体目标板签核。
- 后续 PCB 要求 D1 靠近 J1、缩短双向连接分支、保持连续参考地；按实际叠层计算差分线几何。上电后需验证双向插接枚举、TX/RX 回环与目标板互通。没有执行这些测试。

## 验收和反例

初次 DRC 报 U1、C3、C4 的 ATTRMATCHCODE。核实库型号、料号和值后，恢复 U1 的型号表达式和 C3/C4 的数值表达式并设置可见，调整与脚号重叠的网络名，重新导出 PNG 检查。未放宽规则。

关闭已保存的测试会话并离线重开。14 个器件无重叠，严格 DRC 通过，56 个逻辑脚与预期一致。另从文件夹工程和 BOM 核对了 10 组物料、56 个封装焊盘编号以及 J1.A8、J1.B8、U1.4、U2.4 的 NC 标志。未检查实际板上的焊盘几何。

在独立副本中仅交换 J1.B6 和 B7 网络，保留 A 面和预期表。首次连续写入后只有 B7 读回变化，确认 B6 仍为旧值后单独更新该脚。保存复验时严格 DRC 仍通过，预期检查报告两处错脚。反例不进入正式工程。

原生 P1.esch2 严格格式校验缺少 7 个封装字段（bold ×2、italic ×2、padLen ×3）。兼容模式为 0 错误、8 警告。未擅自改写库数据，不能宣称严格格式或制造验收通过。

## 复查已有工程

在独立工程副本中打开 .eprj3，按[仓库说明](../../README.md)核对当前会话路径和工程 UUID。使用仓库根目录为工作目录，替换下面两个 ID。副本可能分配新 UUID。此命令只检查原理图，不进行绘图。

```python
import json, subprocess
from pathlib import Path

session, project = "会话 ID", "已核对的工程 UUID"
pins = json.loads(Path("examples/usb-uart/expected.json").read_text(encoding="utf-8"))
reply = json.loads(subprocess.check_output([
    "lceda-pro", "invoke", "--session", session, "--timeout", "90000",
    "--args", json.dumps(dict(project=project, scope="schematic", expected=pins)),
    "--code-file", ".agents/skills/wisheda/scripts/audit.js"
]))
print(reply)
if not reply.get("ok") or reply["value"]["checksPassed"] is not True:
    raise SystemExit(1)
```
