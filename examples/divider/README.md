# 分压测量板 · 原理图验证案例

用 [需求](brief.json) 独立写出 [8 个逻辑引脚的目标网络](expected.json)。[绘图脚本](draw.js) 仅用于复现这一张原理图，没有读取预期表。每个端子的 1 脚为信号，2 脚为地。

## 电路依据

J1 输入经 R1 到 SENSE，R2 从 SENSE 接地。J2 测量 SENSE 相对地的电压。仅用于室温直流测量，不能用作稳压电源。忽略信号源内阻，测量仪为纯电阻负载，未考虑动态采样。

| 位号 | 候选件及依据 | 用途 |
| --- | --- | --- |
| R1、R2 | [UNI-ROYAL 0603WAF1001T5E / C21190](https://www.lcsc.com/product-detail/C21190.html)，0603，1 kΩ ±1%，100 mW | 分压 |
| J1、J2 | [Ckmtw B-2100S02P-A110 / C124375](https://www.lcsc.com/product-detail/C124375.html)，1×2，2.54 mm 直插 | 输入与测量 |

分压系数 k = 1 / (1 + R1/R2 + R1/R表)。输入为 0 V 时直接检查输出为 0 V。5 V 输入下的最坏组合如下。

| 条件 | R1 | R2 | R表 | 系数 | 输出 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 最小 | 1010 Ω | 990 Ω | 1 MΩ | 0.494753 | 2.47376 V |
| 最大 | 990 Ω | 1010 Ω | 开路 | 0.505000 | 2.52500 V |

两端均落在要求的 0.49 至 0.51 内。最大总电流小于 2.53 mA，每个电阻的功耗均小于 6.47 mW。上述为容差计算，未实测。已核对库料号、符号及目录参数，未完成厂家图纸、实际焊盘和温漂核验，不作生产签核。

## 复现

从仓库根目录执行。使用已登录且可查系统库的嘉立创 EDA 专业版半离线客户端。在编辑器里创建**空白**文件夹工程，名称以 `WishEDA-Divider-` 开头，保留默认单板和一张 A4 图页。不要在已有设计上执行绘图。运行 `lceda-pro session list | Out-String` 核对窗口，得到会话 ID。先执行需求检查。

```powershell
python .agents/skills/wisheda/scripts/review.py examples/divider/brief.json
```

在 Python 3.10+ 交互环境中执行下列代码。把会话 ID 换成本次实际值，检查打印的工程名与 UUID 再继续。

```python
import json, subprocess
from pathlib import Path
session = "当前会话 ID"

def invoke(*args):
    raw = subprocess.check_output(["lceda-pro", "invoke", "--session", session,
                                   "--timeout", "120000", *args])
    result = json.loads(raw)
    if not result.get("ok"):
        raise RuntimeError(result.get("error"))
    return result["value"]

project = invoke("--code", "return await eda.dmt_Project.getCurrentProjectInfo()")
print(project["friendlyName"], project["uuid"])
params = {"project": project["uuid"]}
```

仅在确认目标为空白工程后执行一次。超时先检查画布，禁止直接重放。

```python
print(invoke("--code-file", "examples/divider/draw.js", "--args", json.dumps(params)))
```

保存并重开，重新执行上面的会话核对代码以更新 params，**跳过绘图**。执行下面的只读检查。

```python
expected = json.loads(Path("examples/divider/expected.json").read_text(encoding="utf-8"))
args = dict(params, scope="schematic", expected=expected)
report = invoke("--code-file", ".agents/skills/wisheda/scripts/audit.js", "--args", json.dumps(args))
print(report)
```

反例在另一份工程副本上操作。保持两条输出导线端点不动，把 J2 上下翻转，使脚 1 在下、脚 2 在上。注意禁用随动或重新接线，确认上方导线仍为 SENSE，下方为 GND。重新定位会话并使用同一份 expected 只读检查。不可改动测试基线来适配反例。

## 实际记录

本机嘉立创 EDA 专业版 4.1.140。正例为半离线创建并离线重开，反例在离线临时副本上将 J2 的 mirror 设为 true、rotation 设为 180，读回脚 1 在 (880,530)、脚 2 在 (880,540)。

| 结果 | 正例 | J2 反接 |
| --- | --- | --- |
| 原理图严格 DRC | 通过 | 通过 |
| 检查器件 / 重叠 | 4 / 0 | 4 / 0 |
| 逻辑引脚数 | 8 | 8 |
| intentDifferences | 空数组 | J2.1 期望 SENSE 实为 GND，J2.2 期望 GND 实为 SENSE |
| checksPassed | true | false |

Agent 已查看原理图 PNG 并核对分区、节点和引脚。单文件严格格式检查另有 6 处封装必填字段缺失（bold、italic、padLen 各两处），兼容模式 0 错误、7 警告。未修改原生封装消除提示。本例不包含 PCB、制造文件或实物测试，也不构成跨模型验证。

## 原生操作片段实测

本轮沿用本目录需求与独立引脚表，在 4.1.140 新建半离线空白工程，按[第一版原理图指南](../../.agents/skills/wisheda/references/first-sheet.md)中的操作逐步绘制。没有运行 draw.js。两处 VIN 短引线用同名网络相连，SENSE 与 GND 各有分支。器件位置和拐点在本轮重新规划。

- 创建后原会话失效。完整复制已落盘的空白工程并按新路径打开，重新核对 UUID。确认 parts 和 wires 为空后继续。
- C124375 返回两条同封装记录，按厂家型号筛出 B-2100S02P-A110。首次放置 J1 后将 Footprint 当作名称，误报失败。读回确认 J1 已存在，正确字段为 FootprintName。重复位号尝试被拦截，没有产生第二个 J1。
- 以旧导线数量重试最后一条线，在写入前被拦截。添加文字时宿主输出异常，回读发现说明已经存在，仅继续添加剩余说明。
- 离线重开后按完整 expected.json 运行 check.py schematic。4 个器件无重叠，8 个逻辑脚与预期一致，严格 DRC 通过。readability.js 查到 12 段导线、27 个文字框、8 个引脚出线，无提示，已目视检查 PNG。单文件严格格式仍有 6 个必填字段缺失。未设计 PCB，飞线不适用，未打样。

此轮验证单项操作及恢复路径。测试使用已知电路与物料，不能据此推断小模型的独立完成率。
