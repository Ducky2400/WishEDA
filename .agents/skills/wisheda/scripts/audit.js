// Async body for lceda-pro invoke. Use a dedicated copy: activating tabs changes focus.
const id = __CLI__.args?.project;
const scope = __CLI__.args?.scope === undefined ? 'board' : __CLI__.args.scope;
requireState(['schematic', 'board'].includes(scope), 'invalid scope');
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
        requireState(typeof ref === 'string' && ref.trim() && !refs.has(ref), 'missing or duplicate reference');
        refs.add(ref);
        const entries = Object.entries(c.pinInfoMap);
        requireState(entries.length, 'no pins for ' + ref);
        for (const [pin, info] of entries) {
            const key = JSON.stringify([ref, pin]);
            requireState(pin.trim() && typeof info.net === 'string', 'missing net for ' + key);
            rows.set(key, info.net);
        }
    }
    requireState(rows.size, 'empty netlist');
    return {rows, count: refs.size};
}
function intent(entries) {
    if (entries === undefined && scope === 'board') return null;
    requireState(Array.isArray(entries) && entries.length, 'expected pin list required');
    const rows = new Map();
    for (const entry of entries) {
        requireState(Array.isArray(entry) && entry.length === 3 &&
            entry.every(v => typeof v === 'string' && v === v.trim()) &&
            entry[0] && entry[1], 'invalid expected pin');
        const key = JSON.stringify(entry.slice(0, 2));
        requireState(!rows.has(key), 'duplicate expected pin ' + key);
        rows.set(key, entry[2]);
    }
    return rows;
}
function compare(left, right, leftName, rightName) {
    const changes = [];
    for (const key of new Set([...left.keys(), ...right.keys()])) {
        if (left.get(key) !== right.get(key)) {
            changes.push({pin: JSON.parse(key), [leftName]: left.get(key) ?? null,
                [rightName]: right.get(key) ?? null});
        }
    }
    return changes;
}
async function drc(api) {
    const strict = await api.check(true, false, false);
    const details = await api.check(true, false, true);
    requireState(typeof strict === 'boolean' && Array.isArray(details), 'invalid DRC response');
    return {strict, details};
}
const expected = intent(__CLI__.args?.expected);
await guard();
const boards = await eda.dmt_Board.getAllBoardsInfo();
const b = boards[0];
requireState(boards.length === 1 && b.schematic?.page?.length === 1 &&
    (scope === 'schematic' || b.pcb?.uuid), 'expected one board and one page');
const page = b.schematic.page[0].uuid;
await activate(page);
requireState((await eda.sch_Document.waitForAllDocsConsistent())?.ok, 'schematic not synchronized');
const {rows: sch, count} = pins(await eda.sch_Netlist.getNetlist());
const schematic = await drc(eda.sch_Drc);
const overlap = await eda.sch_Document.checkComponentOverlaps();
requireState((await eda.dmt_Schematic.getCurrentSchematicPageInfo())?.uuid === page, 'wrong page');
await guard();
const intentDifferences = expected ? compare(expected, sch, 'expected', 'schematic') : null;
const clean = r => r.strict && r.details.length === 0;
const schematicPassed = clean(schematic) && !intentDifferences?.length &&
    overlap.pageUuid === page && overlap.checkedCount === count &&
    Array.isArray(overlap.overlaps) && !overlap.overlaps.length &&
    Array.isArray(overlap.uncheckedComponents) && !overlap.uncheckedComponents.length;
const report = {scope, schematic, overlap, uniquePins: sch.size, intentDifferences};
if (scope === 'schematic') return {...report, checksPassed: schematicPassed};

await activate(b.pcb.uuid);
const {rows: pcb} = pins(await eda.pcb_Net.getNetlist());
const layout = await drc(eda.pcb_Drc);
const lines = await eda.pcb_Document.getRatlines();
await guard();
requireState((await eda.dmt_Pcb.getCurrentPcbInfo())?.uuid === b.pcb.uuid, 'wrong PCB');
const differences = compare(sch, pcb, 'schematic', 'pcb');
const checksPassed = schematicPassed && clean(layout) && !differences.length &&
    lines.total === 0 && lines.hasMore === false && Array.isArray(lines.items) && !lines.items.length;
return {...report, checksPassed, layout, ratlines: lines.total, differences};
