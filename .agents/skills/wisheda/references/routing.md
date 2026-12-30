# PCB 布线质量复查

用于已有连线的 PCB。通过 geometry.js 激活已核对的独立副本并只读采集，不改布局、不重铺、不保存。先看工程规则与板厂工艺，再按下列步骤排查。可用原生 API 实施局部改动，工具不生成走线。

## 操作

在技能目录按[几何读取](geometry.md)核对会话、工程和 PCB 身份。PowerShell 7 示例将报告写到本次运行目录中一个新文件，$out 由调用者指定。

```powershell
python scripts/routing.py --session $session --project $project --pcb $pcb | Set-Content -Encoding utf8 $out
$status = $LASTEXITCODE
$r = Get-Content -Raw -Encoding utf8 $out | ConvertFrom-Json
if ($status -eq 2) { throw $r.error }
$r.coverage
$r.skipped
$r.byCode
$r.clusters
$r.issues | Select-Object -First 5 | ConvertTo-Json -Depth 6
```

退出 0 表示本次已检查范围内无提示，1 表示有候选问题、跳过项或没有可查直线，2 表示输入或执行失败。先检查 coverage 和 skipped。只审局部时按 net、pad、via 或 at 筛选 issues，坐标和距离单位 mil。hints 给出各类提示的处理方向。同一 via 触发多类提示会汇总在 clusters。每条提示不等于一个独立缺陷。

需要离线复查时，用 geometry.js 传入 project、pcb 和 `"routing":true`，检查 ok 后将返回的 **value** 完整保存为 JSON，再运行 `python scripts/routing.py --snapshot snapshot.json`。板子改动后重新采集。快照仅用于重现，不能当成新版本的验收结果。

## 先核实位置，再决定是否改线

1. 钻孔和焊盘。drill_pad 表示钻孔投影与焊盘外形相交，先核对制造、装配工艺及实际阻焊开窗。via_pad 表示过孔铜环靠近焊盘。edgeMil 和 holeGapMil 分别从焊盘边缘量到过孔外圆和钻孔，负值表示侵入。检查同网和异网，同网也要评估焊接。默认 `--via-gap 8` 提示小于 8 mil 的铜边距，接触或重叠总会提示。
2. 分支和换层。按同网同层的端点、落在线段上的端点和过孔中心建立节点。普通 T 形不计为直角转弯。branch_near_via 提示分支中心距孔中心不超过一个过孔外径，倍数用 `--branch-diameters` 调整。insideCopperDisk 表示点落在过孔外圆范围，仍需对照钻孔。close_via_pair 仅标记同一条直线两端的同网过孔，中心距不超过较大外径两倍。核实换层、载流、回流和受保护网络后再判断能否简化。
3. 折角和短线。按节点向外的射线计算最小夹角，低于 89° 提示 acute，两臂 89° 至 91° 提示 right_angle。焊盘或过孔内的角点不单报折角。short_segment 默认提示长度小于一倍线宽的直线，倍数用 `--short-widths` 调整。中心线完全落在同一常规焊盘或过孔外圆内的短段计入 internalShort，不重复提示。保留有目的的分支、变宽、等长和阻抗过渡。
4. 出线和丝印。pad_corner 检查从矩形焊盘内向外的线段，中心线与边缘交点距角点不超过半线宽时提示。silk_pad_box、silk_hole_box 只比较文字框与焊盘框或钻孔投影。用最终 Gerber 放大核实字形和开窗。普通覆阻焊线路与文字在屏幕重叠不单独报告。
5. 优先检查多问题聚集的同一个位置。分支点落在铜环边缘时，可比较移至孔中心、沿主干移远或重新规划扇出。若允许改版，保留副本，只改已核实的位置。重铺、保存重开后重跑 board 审核和本检查，比较实际改动、网表、飞线与严格 DRC。不得只为消除提示改变制造规则或删除必要过孔。

未指定位置时按[从整板自主选区](local-route.md#从整板自主选区)聚类并提取保护端点。允许修改时按[局部布线试改](local-route.md)生成候选并验证回退。

## 同网残线

- trace_overlap 表示同层同网中心线有正长度重合，按端点分段报告重复覆盖。仅共用端点不算重复。
- trace_cycle 标出闭合独立回路的边，包含已知端点、落在线上的接点及顶底层普通过孔中心。该边只是定位线索，不能据此判定哪条是旧线。先查并联载流、接地、屏蔽等设计意图。
- trace_stub 检查有已知焊盘或孔的网层中，从分支节点直接伸出的单段自由端。需人工排除铺铜连接、测试点、射频支线。多段尾线和无端点的跨线相交不完整覆盖。
- 试改时 apply-route.js 在删除后复核余下线段数量和身份，失败即停止追加。重开后 local_route.py 按预演结果核对保留线 ID、线段几何与数量、焊盘、过孔及可见丝印。保留失败副本供定位，禁止仅凭 DRC 放行。

## 覆盖边界

上述数值是可读性与可制造性复查的起始值，不能替代板厂限值。适合中小板，按网分组，密集网络可能耗时。仅分析器件焊盘、普通通孔过孔、直线、可见属性和独立文字。支持旋转直角矩形、圆、长圆及板坐标的单一闭合直边多边形。特殊焊盘、圆角矩形、非圆椭圆、盲孔等列为跳过。未建模圆弧、铺铜、铜皮焊盘、独立焊盘、无端点交叉、阻焊扩展和实际丝印笔画。覆铜连通性、差分回流和工艺须另核。
