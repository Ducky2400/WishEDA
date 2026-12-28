// A reproducible fixture for the demo only. Deliberately independent of expected.json.
const projectId = __CLI__.args.project;
function check(ok, reason) {
    if (!ok) throw Error(reason);
}
function value(result) {
    check(result?.ok, JSON.stringify(result?.error));
    return result.value;
}
const project = await eda.dmt_Project.getCurrentProjectInfo();
check(projectId && project?.uuid === projectId && project.friendlyName.startsWith('WishEDA-Divider-'),
    'use a fresh WishEDA-Divider- project');
const boards = await eda.dmt_Board.getAllBoardsInfo();
const sch = boards[0]?.schematic;
check(boards.length === 1 && sch?.page?.length === 1, 'expected one page');
const page = sch.page[0];
const tab = await eda.dmt_EditorControl.openDocument(page.uuid);
check(tab && await eda.dmt_EditorControl.activateDocument(tab) &&
    await eda.dmt_EditorControl.waitForDocumentReady(tab), 'open page');
check((await eda.sch_Document.waitForAllDocsConsistent()).ok, 'sync');
const existing = await eda.sch_PrimitiveComponent.getAll();
check(existing.length <= 1 && !existing.some(c => c.getState_Designator()) &&
    !(await eda.sch_PrimitiveWire.getAll()).length &&
    !(await eda.sch_PrimitiveText.getAll()).length, 'expected blank page');
const target = {projectId, schematicName: sch.name, pageName: page.name};
const libraryUuid = await eda.lib_LibrariesList.getSystemLibraryUuid();
const header = 'B-2100S02P-A110', resistor = '0603WAF1001T5E';
for (const [model, part] of [[header, 'C124375'], [resistor, 'C21190']]) {
    const matches = await eda.lib_Device.search(model, libraryUuid);
    check(matches.some(d => d.name === model && d.otherProperty['Supplier Part'] === part), model);
}
check((await eda.dmt_Project.getCurrentProjectInfo())?.uuid === projectId &&
    (await eda.dmt_Schematic.getCurrentSchematicPageInfo())?.uuid === page.uuid, 'context changed');
for (const [designator, name, x, y, rotation, ends] of [
    ['J1', header, 250, 465, 0, [[230,470],[230,460]]],
    ['R1', resistor, 490, 540, 0, [[470,540],[510,540]]],
    ['R2', resistor, 620, 460, 270, [[620,480],[620,440]]],
    ['J2', header, 900, 535, 0, [[880,540],[880,530]]]
]) {
    const {primitiveId} = value(await eda.sch_SourcePrimitiveComponent.add({
        ...target, designator, libraryUuid, name, x, y, rotation
    }));
    const pins = value(await eda.sch_SourcePin.getGeometry({...target, primitiveId}));
    check(pins.length === 2 && ends.every(([px,py],i) => pins.some(p =>
        p.pinNumber === String(i+1) && p.x === px && p.y === py)), 'check symbol ' + designator);
}
for (const [net, ...line] of [
    ['VIN',230,470,180,470,180,540,470,540],
    ['SENSE',510,540,620,540,880,540],
    ['SENSE',620,540,620,480],
    ['GND',230,460,180,460,180,380,620,380,820,380,820,530,880,530],
    ['GND',620,440,620,380]
]) value(await eda.sch_SourcePrimitiveWire.add({...target,net,line}));
for (const [x,y,text] of [
    [150,695,'DC VOLTAGE DIVIDER     /     REV A'],
    [150,625,'01    INPUT     0 - 5 V DC'],
    [465,625,'02    ATTENUATOR     1 : 2'],
    [840,625,'03    SENSE OUTPUT'],
    [150,290,'J1   1  VIN     2  GND'],
    [465,290,'R1 / R2    1 kOhm    1%    0603'],
    [840,290,'J2   1  SENSE     2  GND'],
    [150,230,'Measurement only. Use a high impedance meter (1 MOhm minimum).']
]) value(await eda.sch_SourcePrimitiveText.add({...target,x,y,text}));
value(await eda.sch_SourceDocument.waitForPersistReady({projectId}));
check((await eda.sch_Document.waitForAllDocsConsistent()).ok, 'sync after drawing');
const components = Object.values(JSON.parse(await eda.sch_Netlist.getNetlist()).components);
const parts = Object.fromEntries(components.map(c => [c.props.Designator, c.props['Supplier Part']]));
check(components.length === 4 && parts.J1 === 'C124375' && parts.J2 === 'C124375' &&
    parts.R1 === 'C21190' && parts.R2 === 'C21190', 'unexpected BOM');
return parts;
