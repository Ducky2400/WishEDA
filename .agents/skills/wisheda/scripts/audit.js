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
    const parts = Object.create(null);
    for (const c of Object.values(JSON.parse(raw).components)) {
        const ref = c.props.Designator;
        requireState(typeof ref === 'string' && ref.trim() && !refs.has(ref), 'missing or duplicate reference');
        refs.add(ref);
        parts[ref] = c.props['Manufacturer Part'] ?? null;
        const entries = Object.entries(c.pinInfoMap);
        requireState(entries.length, 'no pins for ' + ref);
        for (const [pin, info] of entries) {
            const key = JSON.stringify([ref, pin]);
            requireState(pin.trim() && typeof info.net === 'string', 'missing net for ' + key);
            rows.set(key, info.net);
        }
    }
    requireState(rows.size, 'empty netlist');
    return {rows, count: refs.size, parts};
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
const {rows: sch, count, parts: schParts} = pins(await eda.sch_Netlist.getNetlist());
const schematic = await drc(eda.sch_Drc);
const overlap = await eda.sch_Document.checkComponentOverlaps();
requireState((await eda.dmt_Schematic.getCurrentSchematicPageInfo())?.uuid === page, 'wrong page');
await guard();
const intentDifferences = expected ? compare(expected, sch, 'expected', 'schematic') : null;
const clean = r => r.strict && r.details.length === 0;
// Preserve the legacy board-only comparison when expected is absent.
const blockers = [];
if (intentDifferences?.length) blockers.push('intent');
if (!clean(schematic)) blockers.push('schematic_drc');
if (overlap.pageUuid !== page || overlap.checkedCount !== count ||
    !Array.isArray(overlap.overlaps) || overlap.overlaps.length ||
    !Array.isArray(overlap.uncheckedComponents) || overlap.uncheckedComponents.length) {
    blockers.push('overlap');
}
const report = {scope, schematic, overlap, uniquePins: sch.size, intentDifferences, blockers};
function evidence(rows, parts) {
    return {pins: Array.from(rows, ([id, net]) => [...JSON.parse(id), net]), parts};
}
if (__CLI__.args.design) report.schematicEvidence = evidence(sch, schParts);
if (scope === 'schematic') return {...report, checksPassed: !blockers.length};

await activate(b.pcb.uuid);
const {rows: pcb, parts: pcbParts} = pins(await eda.pcb_Net.getNetlist());
const layout = await drc(eda.pcb_Drc);
const lines = await eda.pcb_Document.getRatlines();
await guard();
requireState((await eda.dmt_Pcb.getCurrentPcbInfo())?.uuid === b.pcb.uuid, 'wrong PCB');
if (__CLI__.args.design) {
    report.boardEvidence = evidence(pcb, pcbParts);
    if (__CLI__.args.measureBoard) {
        const file = await eda.pcb_ManufactureData.getPcbInfoFile('dimensions');
        const info = file ? await file.text() : '';
        const spans = info.match(/^ *(?:板子尺寸|PCB Size|Board Size)[：:]\s*([\d.]+) *(mil|mm) *[x×] *([\d.]+) *(mil|mm)\s*$/im);
        const mm = (n, unit) => Number((Number(n) * (unit.toLowerCase() === 'mil' ? 0.0254 : 1)).toFixed(8));
        report.boardEvidence.spans = spans ? [mm(spans[1], spans[2]), mm(spans[3], spans[4])] : null;
        await guard();
        requireState((await eda.dmt_Pcb.getCurrentPcbInfo())?.uuid === b.pcb.uuid, 'wrong PCB');
    }
}
const differences = compare(sch, pcb, 'schematic', 'pcb');
if (differences.length) blockers.push('netlist');
if (!clean(layout)) blockers.push('pcb_drc');
if (lines.total !== 0 || lines.hasMore !== false || !Array.isArray(lines.items) || lines.items.length) {
    blockers.push('ratlines');
}
return {...report, checksPassed: !blockers.length, layout, ratlines: lines.total, differences};
