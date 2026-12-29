const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const AsyncFunction = (async () => {}).constructor;
const read = name => new AsyncFunction('eda', '__CLI__',
    fs.readFileSync(path.join(__dirname, '../.agents/skills/wisheda/scripts', name), 'utf8'));
const geometry = read('geometry.js');
const pins = read('pins.js');
const state = fields => Object.fromEntries(Object.entries(fields).map(([k,v]) => ['getState_' + k, () => v]));
const pad = state({PadNumber: '1', Net: 'A', X: 0, Y: 0, Layer: 1});
function editor(pads = [pad]) {
    const component = {getAll: () => [state({Designator: 'J1', PrimitiveId: 'c'})]};
    return {
        dmt_Project: {getCurrentProjectInfo: () => ({uuid: 'project'})},
        dmt_Board: {getAllBoardsInfo: () => [{pcb: {uuid: 'pcb'},
            schematic: {name: 'sch', page: [{uuid: 'page', name: 'P1'}]}}]},
        dmt_EditorControl: {openDocument: id => id, activateDocument: () => true, waitForDocumentReady: () => true},
        dmt_Pcb: {getCurrentPcbInfo: () => ({uuid: 'pcb'})},
        pcb_PrimitiveComponent: {...component, getAllPinsByPrimitiveId: () => pads},
        pcb_PrimitiveLine: {getAll: () => [state({PrimitiveId: 'line', PrimitiveLock:false, Net: 'A', Layer: 1,
            LineWidth: 2, StartX: 0, StartY: 0, EndX: 10, EndY: 0})]},
        dmt_Schematic: {getCurrentSchematicPageInfo: () => ({uuid: 'page'})},
        sch_Document: {waitForAllDocsConsistent: () => ({ok: true})},
        sch_PrimitiveComponent: component,
        sch_SourcePin: {getGeometry: ({primitiveId}) => ({ok: primitiveId === 'c', value: [{pinNumber: '1', x: 3, y: 4}]})}
    };
}
const args = {project: 'project', pcb: 'pcb', page: 'page', ref: 'J1'};
const route = (points, extra) => ({net: 'B', layer: 1, width: 2, points, ...extra});
const run = (plans, e = editor()) => geometry(e, {args: {...args, plans, clearanceMil: 2}});

test('schematic preserves actual pin coordinates and rejects failed Source results', async () => {
    const e = editor();
    assert.equal((await pins(e, {args}))[0].x, 3);
    e.sch_SourcePin.getGeometry = () => ({ok: false, value: [{}]});
    await assert.rejects(pins(e, {args}), /no pins/);
});
test('refuse wrong identity before switching tabs and recheck active PCB', async () => {
    const e = editor();
    e.dmt_EditorControl.openDocument = () => assert.fail('unexpected tab switch');
    for (const script of [pins, geometry]) {
        await assert.rejects(script(e, {args: {...args, project: 'other'}}), /wrong project/);
    }
    await assert.rejects(geometry(e, {args: {...args, pcb: 'other'}}), /unknown PCB/);
    const changed = editor();
    changed.dmt_Pcb.getCurrentPcbInfo = () => ({uuid: 'other'});
    await assert.rejects(run([], changed), /wrong PCB/);
});
test('intersections, collinear overlap, end caps and exact clearance', async () => {
    for (const [points, gap] of [
        [[[5,-10],[5,10]], -2], [[[1,0],[6,0]], -2], [[[13,0],[20,0]], 1],
        [[[8,3],[12,3]], 1], [[[5,0],[5,10]], -2]
    ]) {
        const result = await run([route(points)]);
        assert.equal(result.issues[0].edgeMil, gap);
        assert.equal(result.lengthMil.A, 10);
        assert.equal(result.lengthMil.B, undefined);
    }
    assert.deepEqual((await run([route([[0,4],[10,4]])])).issues, []);
});
test('skip other layers and same nets but compare plans with each other', async () => {
    const line = [[5,-10],[5,10]];
    assert.deepEqual((await run([route(line, {layer: 2}), route(line, {net: 'A'})])).issues, []);
    const r = await run([route(line, {layer: 2}), route(line, {net: 'C', layer: 2})]);
    assert.deepEqual(r.issues[0].ids, ['plan[1].1', 'plan[0].1']);
});
test('pad anchors are opt-in and never guess between repeated numbers', async () => {
    const plan = route([[3,4],[9,9]], {from: ['J1','1'], layer: 2});
    const r = await run([plan]);
    assert.deepEqual(r.issues.map(i => i.code), ['pad_net','pad_layer','off_center']);
    assert.equal(r.issues[2].offsetMil, 5);
    assert.equal((await run([plan], editor([pad,pad]))).issues[0].matches, 2);
    assert.equal((await run([plan], editor([]))).issues[0].matches, 0);
});
test('reject invalid geometry instead of reporting a clean result', async () => {
    await assert.rejects(run([route([[0,0],[1,1]], {target: ['J1','1']})]), /unknown plan field/);
    for (const points of [[], [[1,2],[1,2]], [[1,2],[null,2]]]) {
        await assert.rejects(run([route(points)]), /invalid|zero length/);
    }
});

test('routing snapshot reads sizes and visible silk only and rechecks identity', async () => {
    const e = editor([state({PadNumber:'1', Net:'A', Layer:1, X:2, Y:3, Rotation:90,
        Pad:['RECT',10,20,0], SpecialPad:[]})]);
    e.pcb_PrimitiveVia = {getAll:()=>[state({PrimitiveId:'via',PrimitiveLock:false,Net:'B',X:3,Y:4,Diameter:12,HoleDiameter:6,ViaType:0})]};
    e.pcb_PrimitiveAttribute = {getAll:()=>[state({KeyVisible:false,ValueVisible:false,Layer:3})]};
    e.pcb_PrimitiveString = {getAll:()=>[state({PrimitiveId:'caption',Text:'Input',Layer:3})]};
    e.pcb_Primitive = {getPrimitivesBBox:()=>({minX:1,maxX:2,minY:3,maxY:4})};
    const options = {args:{...args,routing:true}};
    const snap = await geometry(e,options);
    assert.equal(snap.pcb,args.pcb);
    assert.equal(snap.vias[0].hole,6);
    assert.equal(snap.pads[0].rotation,90);
    assert.deepEqual(snap.silk.map(s=>s.text),['Input']);
    await assert.rejects(geometry(e,{args:{...options.args,clearanceMil:6}}),/candidates/);
    e.pcb_Primitive.getPrimitivesBBox = () => { e.dmt_Pcb.getCurrentPcbInfo = () => null; };
    await assert.rejects(geometry(e,options),/wrong PCB/);
});
