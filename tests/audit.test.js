// Simulated editor responses. Node is only needed for these regression tests.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const AsyncFunction = (async () => {}).constructor;
const script = fs.readFileSync(path.join(__dirname, '../.agents/skills/wisheda/scripts/audit.js'), 'utf8');
const audit = new AsyncFunction('eda', '__CLI__', script);
const args = {args: {project: 'test'}};
function editor() {
    const list = () => JSON.stringify({components: {
        a: {props: {Designator: 'J1'}, pinInfoMap: {1: {net: 'GND'}, 2: {net: ''}}}
    }});
    const drc = {check: (strict, ui, details) => details ? [] : true};
    return {
        dmt_Project: {getCurrentProjectInfo: () => ({uuid: 'test'})},
        dmt_Board: {getAllBoardsInfo: () => [{schematic: {page: [{uuid: 's'}]}, pcb: {uuid: 'p'}}]},
        dmt_EditorControl: {openDocument: id => id, activateDocument: () => true, waitForDocumentReady: () => true},
        dmt_Schematic: {getCurrentSchematicPageInfo: () => ({uuid: 's'})},
        dmt_Pcb: {getCurrentPcbInfo: () => ({uuid: 'p'})},
        sch_Document: {
            waitForAllDocsConsistent: () => ({ok: true}),
            checkComponentOverlaps: () => ({pageUuid: 's', checkedCount: 1, overlaps: [], uncheckedComponents: []})
        },
        sch_Netlist: {getNetlist: list}, pcb_Net: {getNetlist: list},
        sch_Drc: drc, pcb_Drc: drc,
        pcb_Document: {getRatlines: () => ({total: 0, hasMore: false, items: []})}
    };
}
test('matching nets and complete checks pass', async () => {
    const report = await audit(editor(), args);
    assert.equal(report.checksPassed, true);
    assert.equal(report.intentDifferences, null);
});
const reference = [['J1', '1', 'GND'], ['J1', '2', '']];
const request = (expected, scope = 'schematic') => ({args: {project: 'test', scope, expected}});
test('schematic audit skips PCB and checks all pins including NC', async () => {
    const e = editor();
    delete e.pcb_Net;
    e.dmt_Board.getAllBoardsInfo = () => [{schematic: {page: [{uuid: 's'}]}}];
    const result = await audit(e, request(reference));
    assert.equal(result.checksPassed, true);
    assert.deepEqual(result.intentDifferences, []);
    assert.equal('layout' in result, false);
    const partial = await audit(e, request([reference[0], ['J1','3','']]));
    assert.equal(partial.checksPassed, false);
    assert.deepEqual(partial.intentDifferences, [
        {pin: ['J1','3'], expected: '', schematic: null},
        {pin: ['J1','2'], expected: null, schematic: ''}
    ]);
});
test('identical SCH and PCB mistakes still fail independent intent', async () => {
    const expected = [['J1','1','VIN'], reference[1]];
    const result = await audit(editor(), request(expected, 'board'));
    assert.deepEqual(result.differences, []);
    assert.equal(result.checksPassed, false);
    assert.deepEqual(result.intentDifferences, [{pin: ['J1','1'], expected: 'VIN', schematic: 'GND'}]);
});
test('invalid scope or incomplete intent cannot silently disable comparison', async () => {
    await assert.rejects(audit(editor(), request(reference, 'sch')), /invalid scope/);
    for (const bad of [undefined, null, [], [reference[0],reference[0]], [['J1', 1, 'VIN']], [['J1','1',null]]]) {
        await assert.rejects(audit(editor(), request(bad)), /expected pin/);
    }
});
test('rejects wrong project or empty board', async () => {
    await assert.rejects(audit(editor(), {}), /project mismatch/);
    const e = editor();
    e.pcb_Net.getNetlist = () => '{"components":{}}';
    await assert.rejects(audit(e, args), /empty netlist/);
});
test('reports changed nets and missing NC pins', async () => {
    const e = editor();
    e.pcb_Net.getNetlist = () => JSON.stringify({components: {
        b: {props: {Designator: 'J1'}, pinInfoMap: {1: {net: 'VBUS'}}}
    }});
    const result = await audit(e, args);
    assert.equal(result.checksPassed, false);
    assert.deepEqual(result.differences.map(d => d.pcb), ['VBUS', null]);
});
test('incomplete coverage, partial ratlines and DRC errors block acceptance', async () => {
    for (const mutate of [
        e => { e.sch_Document.checkComponentOverlaps = () => ({checkedCount: 0}); },
        e => { e.pcb_Document.getRatlines = () => ({items: [], hasMore: true}); },
        e => { e.pcb_Drc = {check: (s, ui, details) => details ? [{count: 1}] : false}; }
    ]) {
        const e = editor();
        mutate(e);
        assert.equal((await audit(e, args)).checksPassed, false);
    }
});

test('stage blockers put upstream faults before board symptoms', async () => {
    const e = editor();
    e.sch_Drc = {check: (s, ui, details) => details ? [{count: 1}] : false};
    e.sch_Document.checkComponentOverlaps = () => ({checkedCount: 0});
    e.pcb_Net.getNetlist = () => JSON.stringify({components: {
        b: {props: {Designator: 'J1'}, pinInfoMap: {1: {net: 'VIN'}}}
    }});
    e.pcb_Drc = e.sch_Drc;
    e.pcb_Document.getRatlines = () => ({items: [], total: 0, hasMore: true});
    const result = await audit(e, request([reference[0]], 'board'));
    assert.deepEqual(result.blockers, ['intent', 'schematic_drc', 'overlap', 'netlist', 'pcb_drc', 'ratlines']);
    assert.equal(result.checksPassed, false);
});

test('optional evidence comes from each live netlist, dimensions from board information', async () => {
    const e = editor();
    e.pcb_Net.getNetlist = () => JSON.stringify({components: {
        a: {props: {Designator:'J1', 'Manufacturer Part':'M'}, pinInfoMap:{1:{net:'ALT'},2:{net:''}}}
    }});
    const options = {args:{...request(reference,'board').args, design:true, measureBoard:true}};
    for (const [info, expected] of [['板子尺寸: 1000mil x 2000mil\r\n',[25.4,50.8]],
        ['Board Size: 15.5mm × 8mm',[15.5,8]], ['unknown',null]]) {
        e.pcb_ManufactureData = {getPcbInfoFile: async () => ({text:()=>info})};
        const r = await audit(e,options);
        assert.deepEqual(r.boardEvidence.spans,expected);
        assert.equal(r.boardEvidence.parts.J1,'M');
        assert.equal(r.boardEvidence.pins[0][2],'ALT');
        assert.equal(r.schematicEvidence.pins[0][2],'GND');
        assert.equal(r.checksPassed,false);
    }
});
