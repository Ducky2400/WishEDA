# 原生几何读取与候选走线预检

两段 JS 都是可单独运行、可拆用的原生 API 示例。可以直接查本机 API 完成同类操作。脚本只打开和激活文档、读取数据，不绘图、不保存。运行前按 [CLI 边界](cli.md) 核对独立会话及工程路径。在技能目录使用 PowerShell 7.3+ 默认参数传递方式。先检查当前工程和文档树。

```powershell
lceda-pro invoke --session $session --code 'return [(await eda.dmt_Project.getCurrentProjectInfo()).uuid,await eda.dmt_Board.getAllBoardsInfo()]' | Out-String
```

从已核对的工程和目标板分别取工程 UUID、schematic.page 中目标图页的 uuid、pcb.uuid，赋给 `$project`、`$page`、`$pcb`。以下例子只需填当前操作用到的变量。重开副本后重新确认。

## 按位号查原理图引脚

```powershell
$a = @{project=$project; page=$page; ref='U1'} | ConvertTo-Json -Compress
$r = lceda-pro invoke --session $session --code-file scripts/pins.js --args $a | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or !$r.ok) { throw "查引脚失败 $($r.error.message)" }
$r.value | Format-Table
```

用 `pinNumber` 找脚，以实际 `x,y` 为接线点，按 `side` 向外引出。这里使用原理图坐标。若 `direction` 为 Undefined，查手册，不能从左右位置推断电气方向。脚本限单页内唯一位号，多部件需逐个识别图元。调整旋转或镜像后重读。

## PCB 先读后算

```powershell
$params = @{project=$project; pcb=$pcb}
$a = $params | ConvertTo-Json -Depth 8 -Compress
$r = lceda-pro invoke --session $session --code-file scripts/geometry.js --args $a | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or !$r.ok) { throw "查板失败 $($r.error.message)" }
$r.value.pads | Where-Object ref -eq 'C4'
$r.value.lengthMil
```

此时只读焊盘、直线和各网已有直线总长。单位 mil。总长包含分支和所有层，不含过孔深度、圆弧和候选线，不能当作点到点长度或电气时延。

要检查候选方案，按下例格式写独立 JSON 数组。数字只用于说明格式，须换成当前板实测数据。每个对象表示同层折线，层 1 为顶层，2 为底层。`from` 和 `to` 可分别省略，提供时代表希望端点正好位于该焊盘中心。走线到过孔或分支点时省略该端的目标。

```json
[{"net":"VOUT","layer":1,"width":8,"points":[[10,20],[30,20],[40,30]],"to":["C1","1"]}]
```

将文件路径赋给 `$planFile`，把本轮要检查的最小线距（mil 数值）赋给 `$gapMil`。沿用上面的 $params。仅检查现有线距可用空数组。没有线距依据时省略 clearanceMil 字段，只核对指定端点。

```powershell
$params.plans = Get-Content -Raw $planFile | ConvertFrom-Json -NoEnumerate
if ($null -eq $gapMil) { $params.Remove('clearanceMil') }
else { $params.clearanceMil = [double]$gapMil }
$a = $params | ConvertTo-Json -Depth 8 -Compress
$r = lceda-pro invoke --session $session --code-file scripts/geometry.js --args $a | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or !$r.ok) { throw "预检失败 $($r.error.message)" }
$r.value | Select-Object planCount,clearanceMil,issues | ConvertTo-Json -Depth 8
```

核对 planCount、clearanceMil 和 issues。返回 ok 只代表调用完成。

- ambiguous_or_missing_pad 时按图元区分缺脚和重复编号。pad_net 或 pad_layer 时核对网络和层。多层焊盘仍需确认孔金属化。off_center 给出中心和偏移，若有意偏心，查实际焊盘轮廓与铜接触后再决定。
- line_clearance 按同层异网直线中心段最短距离减两条半线宽，负值表示重叠，零表示接触。空网络保守处理。按 ids 查 lines，候选编号 plan[0].1 表示第一条折线的第一段。已有线与候选线同时参与，替换旧线时区分将被移除的对象。
- 只适合小板小批量候选，线段两两比较。单一阈值不能表达网络分类规则。未检查焊盘边缘、孔槽、铺铜、弧线、板边和完整连通性。仍须调用原生 DRC、查飞线和网表。
