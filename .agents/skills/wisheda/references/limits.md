# 结构、试排和关键网络

全部尺寸用 mil，沿 geometry.js 的 PCB 坐标，Z=0 为板顶，朝上为正。先做空间规划，再用当前副本的 geometry.json 核对。只接受设计提供的尺寸和工艺限制。以下数值仅演示格式。

## 结构与使用空间

[项目文件](project.md) 可加 concept，值为不带 anchor 的 volumes 对象，建板前检查电池、磁铁、屏幕、壳壁、焊脚、插头行程和按键操作空间。每个盒子表示一个互斥空间，box 为 [xmin,ymin,zmin,xmax,ymax,zmax]。将公差和操作余量计入包络，允许接触。壳体用多个实体壁段表示。开孔或嵌套件不能用整机外框代替。

有板后将 limits.json 的相对路径填入 project.json 的 limits。--run 仅在原始复验哈希与 PCB 身份一致时用当前限制复算。保存每版限制与项目文件，旧的 verify 清单仅覆盖其原有输入。limits.json 示意：

```json
{
  "pcb":"board-id",
  "volumes":{
    "plug":{"anchor":["J1","1"],"box":[-120,-320,-40,120,-100,200]},
    "wall":{"box":[0,0,-80,80,100,300]}
  },
  "classes":{
    "power":{"nets":["VCC"],"minWidth":12},
    "usb":{"nets":["DP","DN"],"maxSkew":20,"maxVias":2},
    "rf":{"nets":["ANT"],"maxLength":300}
  },
  "keepouts":{"antenna":[500,500,700,800]}
}
```

anchor 表示相对唯一焊盘中心的 XY 偏移，Z 仍相对板顶。把同一 volumes 对象传入[试排计划](floorplan.md)，平移时自动跟随锚点，转向须重算包络，含锚点的旋转候选会报错。keepouts 在限制文件中是具名全层走线和过孔禁区，与试排计划原有的器件禁区数组分开。

## 离线操作

```
python scripts/search_placement.py geometry.json plan.json generated.json --step 20 --passes 3
python scripts/floorplan.py geometry.json generated.json candidates.html
python scripts/board_limits.py geometry.json limits.json --previous old.json
```

试排沿用至少两案的计划，按问题数、待核项、穿框数、关键距离及 HPWL 依次比较。仅在 movable 内逐件搜索八向平移，保留原案，最多十轮，新文件独占创建。局部最优可能仍有冲突。照原流程看图、确认可改范围并在副本试排。--previous 可省，比较同一 PCB 的焊盘、直线和过孔，忽略 ID 与列表顺序，变更清单只辅助定位，每次仍全量检查声明的限制。

[局部布线](local-route.md) 的 hotspots.py 可加 `--limits limits.json --chamfer`。声明的网络与 --protect-net 取并集，自动候选避开具名禁区，切角只尝试单层直角的局部 45° 替换。保留原有端点、净距、拓扑和质量改善要求。route_choices.py 试改时按原流程带 --snapshot，保留相邻的 hotspots.json 传递禁区。手工计划需单独核查保护项。保存重开后用新快照再测并执行整板复验。

类间网络互斥。minWidth 检查每段线宽，maxLength 为全网直线段总长，maxVias 为每网过孔数，maxSkew 为两网总长差。分支、换层、封装内及传播延迟需另核。禁区按圆端线段和圆形过孔计算边距，接触即报，未覆盖焊盘、铺铜、弧线和金属壳。工具不验证阻抗、载流、天线性能和实物公差。退出 1 表示有冲突或无可行案，2 为输入错误。
