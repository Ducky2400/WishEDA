const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const AsyncFunction = (async () => {}).constructor;
const inspect = new AsyncFunction('eda', '__CLI__', fs.readFileSync(
    path.join(__dirname, '../.agents/skills/wisheda/scripts/readability.js'), 'utf8'));
const state = fields => Object.fromEntries(Object.entries(fields).map(([k,v]) => ['getState_' + k, () => v]));
const box = (minX, minY, maxX, maxY) => ({minX, minY, maxX, maxY});
const args = {project:'p', page:'s'};
test('legacy component pins preserve endpoints and report missing body geometry', async () => {
    const editor = fixture({line:[0,5,-20,5]});
    editor.sch_SourcePin.getGeometry = () => ({ok:true, value:[]});
    editor.sch_PrimitiveComponent.getAllPinsByPrimitiveId = id => {
        assert.equal(id, 'u');
        return [state({PinNumber:'1', X:0, Y:5, Rotation:180})];
    };
    const result = await inspect(editor, {args});
    assert.equal(result.coverage.pinExits, 1);
    assert.ok(result.coverage.skipped.some(s => s.ref === 'U1' && s.reason === 'body_bbox'));
    assert.ok(!result.issues.some(i => i.code === 'pin_exit'));
    editor.sch_PrimitiveComponent.getAllPinsByPrimitiveId = () => [];
    await assert.rejects(inspect(editor, {args}), /missing pin geometry/);
});

function fixture({line, boxes = {}, side = 'left'} = {}) {
    return {
        dmt_Project: {getCurrentProjectInfo: () => ({uuid:'p'})},
        dmt_Board: {getAllBoardsInfo: () => [{schematic:{name:'A', page:[{name:'P', uuid:'s'}]}}]},
        dmt_EditorControl: {openDocument: id => id, activateDocument: () => true, waitForDocumentReady: () => true},
        dmt_Schematic: {getCurrentSchematicPageInfo: () => ({uuid:'s'})},
        sch_Document: {waitForAllDocsConsistent: () => ({ok:true})},
        sch_PrimitiveComponent: {getAll: () => [state({Designator:'U1', PrimitiveId:'u'})]},
        sch_SourcePin: {getGeometry: () => ({ok:true, value:[
            {pinNumber:'1', x:0, y:5, side, bodyBBox:box(5,0,15,10)}
        ]})},
        sch_PrimitiveWire: {getAll: () => line ? [state({Line:line, Net:'A', PrimitiveId:'w'})] : []},
        sch_PrimitiveAttribute: {getAll: () => [
            state({PrimitiveId:'a', Key:'Pin Name', Value:'IN', ValueVisible:true, KeyVisible:false}),
            state({PrimitiveId:'b', Key:'Name', Value:'B', ValueVisible:false, KeyVisible:false})
        ]},
        sch_PrimitiveText: {getAll: () => [state({PrimitiveId:'t', Content:'A'})]},
        sch_Primitive: {getPrimitivesBBox: ([id]) => ({a:box(6,1,9,4), t:box(15,1,20,4), ...boxes})[id]}
    };
}
const run = opts => inspect(fixture(opts), {args});
test('check flag anchors independently of designators and visible label text', async () => {
    async function flags(line) {
        const e = fixture({line});
        const parts = e.sch_PrimitiveComponent.getAll();
        const flag = (x,Name) => state({ComponentType:'netflag',PrimitiveId:String(x),Name,X:x,Y:5});
        e.sch_PrimitiveComponent.getAll = () => [...parts,flag(0,'A'),flag(-5,'A'),flag(-10,'B'),
            flag(-20,'A'),flag(NaN,'A')];
        return inspect(e,{args});
    }
    const r = await flags([0,5,-10,5]);
    assert.equal(r.coverage.components,1);
    assert.equal(r.coverage.netFlags.length,4);
    assert.equal(r.coverage.skipped[0].reason,'netflag_geometry');
    assert.deepEqual(r.issues.map(i=>i.code),['flag_net_review','flag_detached']);
    assert.equal((await flags()).issues.length,3);
});
test('visible paths require named, touching segments, not a label or interior crossing', async () => {
    async function check(line, net='A', pin='2') {
        const e = fixture({line});
        const get = e.sch_SourcePin.getGeometry;
        e.sch_SourcePin.getGeometry = async () => {
            const result = await get();
            result.value.push({pinNumber:'2',x:-10,y:15,side:'bottom'});
            return result;
        };
        return inspect(e,{args:{...args,paths:[[['U1','1'],['U1',pin],net]]}});
    }
    const connected = [0,5,-20,5,-10,5,-10,15];
    assert.equal((await check(connected)).coverage.paths[0].visible,true);
    for (const r of [await check([0,5,-20,5,-10,0,-10,15]), await check(connected,'B'),
                     await check([0,5,-10,5,-10,6,-10,15])]) {
        assert.equal(r.coverage.paths[0].visible,false);
        assert.ok(r.issues.some(i=>i.code==='path_gap'));
    }
    await assert.rejects(check(connected,'A','9'),/ambiguous pin/);
});
test('group real bodies and reject partial or repeated assignments', async () => {
    const e = fixture();
    const parts = ['A','B','C'];
    e.sch_PrimitiveComponent.getAll = () => parts.map(id => state({PrimitiveId:id,Designator:id}));
    e.sch_SourcePin.getGeometry = ({primitiveId}) => {
        const x = 30*parts.indexOf(primitiveId);
        return {ok:true,value:[{pinNumber:'1',x,y:0,side:'left',bodyBBox:box(x,20,x+10,30)}]};
    };
    const runBlocks = blocks => inspect(e,{args:{...args,blocks}});
    const r = await runBlocks({path:['A','C'], supply:['B']});
    assert.equal(r.coverage.blocks[0].box.maxX,70);
    assert.equal(r.issues[0].code,'block_overlap');
    assert.deepEqual((await runBlocks({path:['A','B'],supply:['C']})).issues,[]);
    await assert.rejects(runBlocks({path:['A']}), /unassigned/);
    await assert.rejects(runBlocks({path:['A','A']}), /repeated/);
});
test('flag a whole page of isolated leads, not a single part, direct link or branch', async () => {
    async function sheet(line) {
        const e = fixture({line});
        const parts = e.sch_PrimitiveComponent.getAll();
        e.sch_PrimitiveComponent.getAll = () => [...parts, state({PrimitiveId:'q', Designator:'U2'})];
        const read = e.sch_SourcePin.getGeometry;
        e.sch_SourcePin.getGeometry = async opts => opts.primitiveId !== 'q' ? read(opts) :
            {ok:true, value:[{pinNumber:'1', x:-20, y:5, side:'right', bodyBBox:box(-35,0,-25,10)}]};
        return inspect(e, {args});
    }
    const leads = [-5,5,0,5, -20,5,-15,5];
    const r = await sheet(leads);
    assert.equal(r.coverage.isolatedLeads, 2);
    assert.deepEqual(r.issues.map(i => i.code), ['only_isolated_leads']);
    assert.equal((await sheet([0,5,-20,5])).coverage.isolatedLeads, 0);
    assert.equal((await sheet([...leads, -3,5,-3,9])).coverage.isolatedLeads, 1);
    assert.equal((await sheet([...leads, -5,1,-5,9])).coverage.isolatedLeads, 1);
    assert.deepEqual((await run({line:[0,5,-5,5]})).issues, []);
});
test('ignore hidden fields, native pin text inside body and touching borders', async () => {
    const r = await run();
    assert.equal(r.coverage.labels, 2);
    assert.equal(r.coverage.pinExits, 0);
    assert.deepEqual(r.issues, []);
});
test('locate both text overlaps and symbol intrusion', async () => {
    const r = await run({boxes:{t:box(8,2,16,5)}});
    assert.deepEqual(r.issues.map(i => i.code), ['text_overlap','text_body']);
    assert.equal(r.issues[1].ref, 'U1');
    assert.equal(r.issues[0].a.value, 'A');
});
test('normalized endpoints may be reversed, grouped or branched', async () => {
    for (const line of [[-5,5,0,5,0,5,0,15], [[0,5,0,15],[-5,5,0,5]]]) {
        const r = await run({line});
        assert.equal(r.coverage.segments, 2);
        assert.equal(r.coverage.pinExits, 1);
        assert.deepEqual(r.issues, []);
    }
});
test('check pin exits, diagonals and horizontal or vertical body crossings', async () => {
    const r = await run({line:[0,5,20,5, 10,-1,10,11, 1,2,3,4]});
    assert.deepEqual(r.issues.map(i => i.code), ['pin_exit','wire_body','wire_body','diagonal']);
    assert.equal(r.issues[0].pin,'1');
    assert.deepEqual((await run({side:'top', line:[0,12,0,5]})).issues, []);
});
test('report missing coverage instead of guessing coordinates', async () => {
    const r = await run({line:[0,5,3,5,3,6], side:'unknown', boxes:{t:null}});
    assert.deepEqual(r.coverage.skipped.map(s => s.reason), ['segment_format','text_bbox','pin_side']);
});
test('reject identity changes and failed source reads', async () => {
    const e = fixture();
    await assert.rejects(inspect(e,{args:{...args,page:'other'}}), /check page/);
    e.sch_SourcePin.getGeometry = () => ({ok:false});
    await assert.rejects(inspect(e,{args}), /missing pin/);
    e.dmt_Project.getCurrentProjectInfo = () => ({uuid:'other'});
    await assert.rejects(inspect(e,{args}), /wrong project/);
});

test('use the actual sheet bounds to catch stranded visible labels', async () => {
    const e = fixture({boxes:{sheet:box(-10,-5,20,15),t:box(-2,-20,4,-10)}});
    const parts = e.sch_PrimitiveComponent.getAll();
    e.sch_PrimitiveComponent.getAll = () => [...parts, state({ComponentType:'sheet', PrimitiveId:'sheet'})];
    const r = await inspect(e,{args});
    assert.deepEqual(r.issues.map(i=>i.code), ['outside_frame']);
    assert.equal(r.issues[0].item.id, 't');
    assert.equal(r.coverage.frame.minY,-5);
    assert.equal((await run()).coverage.frame,null);
});
