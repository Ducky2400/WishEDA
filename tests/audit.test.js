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
    assert.equal((await audit(editor(), args)).checksPassed, true);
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
