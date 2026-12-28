// Async body for lceda-pro invoke. Use a dedicated copy: activating tabs changes focus.
const id = __CLI__.args?.project;
function requireState(ok, message) {
    if (!ok) throw Error(message);
}
async function guard() {
    requireState(id && (await eda.dmt_Project.getCurrentProjectInfo())?.uuid === id, 'project mismatch');
}
async function activate(uuid) {
    await guard();
    const tab = await eda.dmt_EditorControl.openDocument(uuid);
    requireState(tab && await eda.dmt_EditorControl.activateDocument(tab) &&
        await eda.dmt_EditorControl.waitForDocumentReady(tab), 'document not ready');
}
function pins(raw) {
    const rows = new Map();
    const refs = new Set();
    for (const c of Object.values(JSON.parse(raw).components)) {
        const ref = c.props.Designator;
        requireState(ref && !refs.has(ref), 'missing or duplicate reference');
        refs.add(ref);
        const entries = Object.entries(c.pinInfoMap);
        requireState(entries.length, 'no pins for ' + ref);
        for (const [pin, info] of entries) {
            const key = JSON.stringify([ref, pin]);
            requireState(typeof info.net === 'string', 'missing net for ' + key);
            rows.set(key, info.net);
        }
    }
    requireState(rows.size, 'empty netlist');
    return {rows, count: refs.size};
}
async function drc(api) {
    const strict = await api.check(true, false, false);
    const details = await api.check(true, false, true);
    requireState(typeof strict === 'boolean' && Array.isArray(details), 'invalid DRC response');
    return {strict, details};
}
await guard();
const boards = await eda.dmt_Board.getAllBoardsInfo();
const b = boards[0];
requireState(boards.length === 1 && b.schematic?.page?.length === 1 && b.pcb?.uuid, 'expected one board and one page');
const page = b.schematic.page[0].uuid;
await activate(page);
requireState((await eda.sch_Document.waitForAllDocsConsistent())?.ok, 'schematic not synchronized');
const {rows: sch, count} = pins(await eda.sch_Netlist.getNetlist());
const schematic = await drc(eda.sch_Drc);
const overlap = await eda.sch_Document.checkComponentOverlaps();
requireState((await eda.dmt_Schematic.getCurrentSchematicPageInfo())?.uuid === page, 'wrong page');
await activate(b.pcb.uuid);
const {rows: pcb} = pins(await eda.pcb_Net.getNetlist());
const layout = await drc(eda.pcb_Drc);
const lines = await eda.pcb_Document.getRatlines();
await guard();
requireState((await eda.dmt_Pcb.getCurrentPcbInfo())?.uuid === b.pcb.uuid, 'wrong PCB');
const differences = [];
for (const key of new Set([...sch.keys(), ...pcb.keys()])) {
    if (sch.get(key) !== pcb.get(key)) {
        differences.push({pin: JSON.parse(key), schematic: sch.get(key) ?? null, pcb: pcb.get(key) ?? null});
    }
}
const clean = r => r.strict && r.details.length === 0;
const checksPassed = clean(schematic) && clean(layout) && !differences.length &&
    overlap.pageUuid === page && overlap.checkedCount === count &&
    Array.isArray(overlap.overlaps) && !overlap.overlaps.length &&
    Array.isArray(overlap.uncheckedComponents) && !overlap.uncheckedComponents.length &&
    lines.total === 0 && lines.hasMore === false && Array.isArray(lines.items) && !lines.items.length;
return {checksPassed, schematic, layout, overlap, ratlines: lines.total, uniquePins: sch.size, differences};
