# 第一版原理图的原生操作

适用单板单页、新建或可恢复的独立副本。示例使用系统库和单部件符号。可直接使用原生 API，按需要取用片段。多部件、私有库或跨页工程需按本机文档另行定位。

## 先在纸面安排一块电路

- 按[选型规范](design.md)冻结独立引脚表。另写一行绘图计划，包含功能、位号、上下游网络、电平、参考地、待核实项。先选接口明确的小块。不要把预期表当成绘图输入。
- 读取当前图框和可用区域，预留标题栏、位号、型号、标注和分支空间。先安排左右接口，再放信号处理和下方回流。若输入脚在左侧且位置为 (px, py)，希望连接点对齐 (tx, ty)，未旋转时符号原点取 (tx−px, ty−py)。旋转后读回实际引脚再定下一器件，不用 PCB 坐标。
- 只画本块，检查实际网表和图像，再扩展下一块。未画齐全图时不要删掉预期行来取得通过。

## 从没有工程开始

已有工程直接跳到下一节。新示例用 `lceda-pro open --headless --mode half_offline | Out-String`。核对返回的 sessionId、headless、mode 和空路径。只在新开的空白半离线会话中执行下面的创建片段一次。使用本机默认工程目录，若需指定工作目录，保存并关闭后完整复制工程文件夹，按新路径打开并重新核对身份。

```js
// create
if (await eda.dmt_Project.getCurrentProjectInfo()) throw Error('not empty');
const name = 'WishEDA-Learn-' + Date.now();
return [name, await eda.dmt_Project.createProject(name,undefined,undefined,undefined,undefined,undefined,'eprj3')];
```

创建片段单独存入临时 create.js，运行 `lceda-pro invoke --session $session --code-file create.js | Out-String`。保留返回名称和 UUID。先用 `lceda-pro invoke --session $session --code 'return await eda.dmt_Project.getCurrentProjectInfo()' | Out-String` 读当前工程。如果仍为空，且创建已完成，将返回的 UUID 赋给 $created，用下面命令打开。若已有不同工程，先查会话，不能直接切换。

```powershell
$a = @{project=$created} | ConvertTo-Json -Compress
lceda-pro invoke --session $session --args $a --code 'if(await eda.dmt_Project.getCurrentProjectInfo())throw Error("not empty");return await eda.dmt_Project.openProject(__CLI__.args.project)' | Out-String
```

等待工程就绪，核对磁盘 .eprj3、当前 UUID、板和图页。未返回当前工程时不要再次创建。4.1.140 本次已有默认板和首页。若工程树仍为空，先查本机 DMT_Project.waitForReady 及建板建页接口，补缺后重新读取工程树。

## 一次调用一项操作

按 [CLI 边界](cli.md) 确认会话，在[几何读取说明](geometry.md)中查工程和图页 UUID。将下表指定片段按顺序复制到临时 step.js，每次覆盖临时文件。每个片段开头都有对应英文短名。不要将全部片段放在同一文件。先用第一行核对现场。

| 目标 | 拼接顺序 | input 字段 |
|---|---|---|
| 读当前器件和导线 | head + snap | 空对象 |
| 查库并读几何 | head + candidate + view | supplierId、model、footprint |
| 放一个器件 | head + candidate + place | 上述三项及 designator、x、y、rotation |
| 添加一条带网络名的线并读回 | head + wire + snap | net、line、wireCountBefore |
| 加一条说明 | head + note | x、y、text |
| 保存并列出说明 | head + save + notes | 空对象 |

PowerShell 7.3+ 使用默认参数传递方式。$stepFile 指向临时 JS。先读回，之后按任务替换 $data。外层 ok 为真后继续检查 value。错误可能发生在写入之后。

```powershell
$data = @{}
$a = @{project=$project; page=$page; input=$data} | ConvertTo-Json -Depth 8 -Compress
$r = lceda-pro invoke --session $session --timeout 90000 --code-file $stepFile --args $a | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or !$r.ok) { throw "暂停写入，核对现状 $($r.error.message)" }
$r.value | ConvertTo-Json -Depth 10
```

## 公共定位与读回

```js
// head
const {project, page, input} = __CLI__.args;
const current = async () => (await eda.dmt_Project.getCurrentProjectInfo())?.uuid;
if (!project || !page || await current() !== project) throw Error('wrong project');
const boards = await eda.dmt_Board.getAllBoardsInfo();
const sch = boards.find(b => b.schematic?.page?.some(p => p.uuid === page))?.schematic;
const doc = sch?.page.find(p => p.uuid === page);
if (!doc || boards.length !== 1 || sch.page.length !== 1) throw Error('expected one board and one page');
const target = {projectId:project, schematicName:sch.name, pageName:doc.name};
const ui = eda.dmt_EditorControl;
const tab = await ui.openDocument(page);
if (!tab || !await ui.activateDocument(tab) || !await ui.waitForDocumentReady(tab)) throw Error('not ready');
function unwrap(r) {
    if (r?.ok !== true) throw Error(JSON.stringify(r?.error ?? 'Source failed'));
    return r.value;
}
async function guard() {
    if (await current() !== project ||
        (await eda.dmt_Schematic.getCurrentSchematicPageInfo())?.uuid !== page) throw Error('wrong context');
}
async function sync() {
    await guard();
    unwrap(await eda.sch_SourceDocument.waitForPersistReady({projectId:project}));
    unwrap(await eda.sch_Document.waitForAllDocsConsistent());
    await guard();
}
await sync();
```

parts 每行依次为位号、料号、封装名、厂家型号、脚号网络对。核对 FootprintName，Footprint 可能是内部标识。wires 每行是网络名和画布线段组。读回的端点顺序可能反转。

```js
// snap
const parts = Object.values(JSON.parse(await eda.sch_Netlist.getNetlist()).components);
const wires = await eda.sch_PrimitiveWire.getAll();
return {parts:parts.map(c => [c.props.Designator,c.props['Supplier Part'],c.props.FootprintName,c.props['Manufacturer Part'],
    Object.entries(c.pinInfoMap).map(([n,p]) => [n,p.net])]),
    wires:wires.map(w => [w.getState_Net(),w.getState_Line()])};
```

## 选型和放置

只读查询示例 `$data = @{supplierId='C21190'; model='0603WAF1001T5E'; footprint='R0603'}`。参数应来自本次选型。缺厂家字段或存在同名候选，先核对库详情、厂家和封装图，不默认取第一条。查到的符号几何不证明封装焊盘映射无误。

```js
// candidate
const {supplierId, model, footprint} = input;
const libraryUuid = await eda.lib_LibrariesList.getSystemLibraryUuid();
if (!libraryUuid || !supplierId || !model || !footprint) throw Error('missing selection');
const list = await eda.lib_Device.searchByProperties({supplierId}, libraryUuid);
const matches = list.filter(d => d.otherProperty?.['Supplier Part'] === supplierId &&
    d.otherProperty?.['Manufacturer Part'] === model && d.footprint?.name === footprint);
if (matches.length !== 1) throw Error('check model and footprint: ' + matches.length);
const device = matches[0];
const geometry = await eda.lib_Symbol.getGeometry(device.symbol.uuid, libraryUuid);
if (!geometry?.pins?.length) throw Error('missing symbol geometry');
```

```js
// view
return {name:device.name, count:list.length, geometry};
```

放置时追加 `$data.designator=$ref; $data.x=$x; $data.y=$y; $data.rotation=0`，角度按本次规划修改。确认已核对实际坐标，按 pinNumber 找脚，不依赖返回次序。若 inner check 失败，先读 snap 和 [pins.js](geometry.md)，不可直接重放。

```js
// place
const {designator, x, y, rotation} = input;
const parts = await eda.sch_PrimitiveComponent.getAll();
if (parts.some(c => c.getState_Designator() === designator)) throw Error('reference in use');
if (!designator || ![x,y,rotation].every(Number.isFinite)) throw Error('check placement');
await guard();
const {primitiveId} = unwrap(await eda.sch_SourcePrimitiveComponent.add({
    ...target, libraryUuid, name:device.name, designator, x, y, rotation
}));
await sync();
const pins = unwrap(await eda.sch_SourcePin.getGeometry({...target, primitiveId}));
const actual = Object.values(JSON.parse(await eda.sch_Netlist.getNetlist()).components)
    .filter(c => c.props.Designator === designator);
if (actual.length !== 1 || actual[0].props['Supplier Part'] !== supplierId ||
    actual[0].props.FootprintName !== footprint || actual[0].props['Manufacturer Part'] !== model)
    throw Error('placed part needs review, do not repeat');
return {designator, pins};
```

## 接线和标注

示例 `$data = @{net=$net; line=@($x1,$y1,$bendX,$y1,$bendX,$y2); wireCountBefore=$count}`。坐标取自实际接线点和本次规划的折点，删除重合折点。$count 是刚读到的 wires 数组长度。先确认这段不存在，数量检查只能发现部分过期输入。此片段只示范正交走线。

从脚沿 side 向外引出，分支在主线上明确给出节点。net 用于实际命名，写入后分别核对目标脚网名和图上标签。两个分开的短引线共用名称时，先确认它们应属于同一网络。不要用普通文字代替电气连接。

```js
// wire
const {net, line} = input;
if (typeof net !== 'string' || !net.trim() || net !== net.trim() ||
    !Array.isArray(line) || line.length < 4 || line.length % 2 || !line.every(Number.isFinite))
    throw Error('invalid net or points');
for (let i=2; i<line.length; i+=2) {
    if ((line[i-2] === line[i]) === (line[i-1] === line[i+1])) throw Error('expected orthogonal segment');
}
const before = await eda.sch_PrimitiveWire.getAll();
if (before.length !== input.wireCountBefore) throw Error('refresh snapshot');
await guard();
unwrap(await eda.sch_SourcePrimitiveWire.add({...target, net, line}));
await sync();
```

给功能块加文字时传入 `$data = @{x=$x; y=$y; text=$caption}`，返回值应为 true。检查输入范围、引脚定义和测量条件是否清楚。

```js
// note
const {x,y,text} = input;
if (![x,y].every(Number.isFinite) || typeof text !== 'string' || !text.trim()) throw Error('check text');
const notes = await eda.sch_PrimitiveText.getAll();
if (notes.some(t => t.getState_X() === x && t.getState_Y() === y)) throw Error('occupied text anchor');
await guard();
unwrap(await eda.sch_SourcePrimitiveText.add({...target,x,y,text}));
await sync();
return (await eda.sch_PrimitiveText.getAll()).some(t =>
    t.getState_X() === x && t.getState_Y() === y && t.getState_Content() === text);
```

## 保存与恢复

```js
// save
await guard();
if (!await eda.sch_Document.save()) throw Error('save failed');
await sync();
```

```js
// notes
return (await eda.sch_PrimitiveText.getAll()).map(t=>[t.getState_X(),t.getState_Y(),t.getState_Content()]);
```

| 现场 | 下一步 |
|---|---|
| 会话丢失 | 先查 session list 和磁盘。仅在无未保存更改的独立副本上重开，重新核对两个 UUID。不要重复创建工程。 |
| 放置报错但位号已出现 | 读 snap 和 pins.js 核对型号、封装、脚号及位置，符合计划就继续下一步。身份不符先定位选型差异。 |
| 接线调用中断 | 等待同步，逐段比对 wires 和实际脚网名，确认缺失才补。超时后操作可能尚在继续。 |
| 文字返回异常 | 用 head + notes 查位置和内容，再决定是否补写。 |
| 本块完成 | 查[可读性](schematic.md#可读性复查)，保存并确认落盘。全图完成后重开，传完整独立表运行 [schematic 审核](cli.md#按阶段审查)，另查格式、料号、封装与图像。 |
