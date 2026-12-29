// Read the selected PCB in a dedicated session. No drawing or saving.
const {project, pcb, clearanceMil, plans = []} = __CLI__.args;
function check(ok, message) {
    if (!ok) throw Error(message);
}
async function guard() {
    check(project && (await eda.dmt_Project.getCurrentProjectInfo())?.uuid === project, 'wrong project');
    check(pcb && (await eda.dmt_Pcb.getCurrentPcbInfo())?.uuid === pcb, 'wrong PCB');
}
check(project && (await eda.dmt_Project.getCurrentProjectInfo())?.uuid === project, 'wrong project');
check(pcb && (await eda.dmt_Board.getAllBoardsInfo()).some(b => b.pcb?.uuid === pcb), 'unknown PCB');
const control = eda.dmt_EditorControl;
const tab = await control.openDocument(pcb);
check(tab && await control.activateDocument(tab) && await control.waitForDocumentReady(tab), 'PCB not ready');
await guard();
const routing = __CLI__.args.routing === true;
const pads = [];
const components = eda.pcb_PrimitiveComponent;
for (const c of await components.getAll()) {
    for (const p of await components.getAllPinsByPrimitiveId(c.getState_PrimitiveId())) {
        const shape = routing ? {shape:p.getState_Pad(), rotation:p.getState_Rotation(),
            special:!!p.getState_SpecialPad()?.length} : {};
        pads.push({...shape, ref: c.getState_Designator(), pin: String(p.getState_PadNumber()),
            net: p.getState_Net(), layer: p.getState_Layer(), at: [p.getState_X(), p.getState_Y()]});
    }
}
const lines = (await eda.pcb_PrimitiveLine.getAll()).map(l => ({
    ...(routing ? {locked:l.getState_PrimitiveLock()} : {}),
    id: l.getState_PrimitiveId(), net: l.getState_Net(), layer: l.getState_Layer(),
    width: l.getState_LineWidth(), a: [l.getState_StartX(), l.getState_StartY()],
    b: [l.getState_EndX(), l.getState_EndY()]
}));
await guard();

// Optional snapshot for offline quality analysis. Keep the ordinary query small.
if (routing) {
    check(!plans.length && clearanceMil === undefined, 'snapshot cannot include candidates');
    const vias = (await eda.pcb_PrimitiveVia.getAll()).map(v => ({
        locked:v.getState_PrimitiveLock(), id:v.getState_PrimitiveId(), net:v.getState_Net(), at:[v.getState_X(), v.getState_Y()],
        diameter:v.getState_Diameter(), hole:v.getState_HoleDiameter(), type:v.getState_ViaType()
    }));
    const silk = [];
    async function addText(t, text) {
        const layer = t.getState_Layer();
        if (!text || ![3,4].includes(layer)) return;
        const id = t.getState_PrimitiveId();
        const box = await eda.pcb_Primitive.getPrimitivesBBox([id]);
        silk.push({id, layer, text, box:box ?? null});
    }
    for (const a of await eda.pcb_PrimitiveAttribute.getAll()) {
        const text = [a.getState_KeyVisible() && a.getState_Key(),
            a.getState_ValueVisible() && a.getState_Value()].filter(Boolean).join(' ');
        await addText(a, text);
    }
    for (const t of await eda.pcb_PrimitiveString.getAll()) await addText(t, t.getState_Text());
    await guard();
    return {unit:'mil', pcb, pads, lines, vias, silk};
}

const point = p => Array.isArray(p) && p.length === 2 && p.every(Number.isFinite);
const distance = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1]);
const issues = [];
const segments = [...lines];
check(Array.isArray(plans), 'plans must be an array');
check(clearanceMil === undefined || (Number.isFinite(clearanceMil) && clearanceMil >= 0), 'invalid clearanceMil');
check(pads.every(p => point(p.at)), 'invalid pad coordinates');

function anchor(id, key, at, plan) {
    const target = plan[key];
    if (target === undefined) return;
    check(Array.isArray(target) && target.length === 2 && target.every(s => typeof s === 'string' && s.trim()),
        id + ': use [designator, pad number] for ' + key);
    const matches = pads.filter(p => p.ref === target[0] && p.pin === target[1]);
    const context = {id, key, target, at};
    if (matches.length !== 1) {
        issues.push({...context, code: 'ambiguous_or_missing_pad', matches: matches.length});
        return;
    }
    const pad = matches[0];
    if (pad.net !== plan.net) issues.push({...context, code: 'pad_net', actual: pad.net, planned: plan.net});
    if (pad.layer !== 12 && pad.layer !== plan.layer) {
        issues.push({...context, code: 'pad_layer', actual: pad.layer, planned: plan.layer});
    }
    const offset = distance(pad.at, at);
    if (offset > 1e-6) issues.push({...context, code: 'off_center', center: pad.at, offsetMil: offset});
}

for (const [i, plan] of plans.entries()) {
    const id = 'plan[' + i + ']';
    const keys = ['net', 'layer', 'width', 'points', 'from', 'to'];
    check(plan && Object.keys(plan).every(k => keys.includes(k)), id + ': unknown plan field');
    const {net, layer, width, points} = plan;
    check(typeof net === 'string' && net.trim() && [1, 2].includes(layer) &&
        Array.isArray(points) && points.length >= 2 && points.every(point), id + ': invalid net/layer/points');
    anchor(id, 'from', points[0], plan);
    anchor(id, 'to', points[points.length - 1], plan);
    for (let j = 1; j < points.length; j++) {
        segments.push({id: id + '.' + j, net, layer, width, a: points[j - 1], b: points[j]});
    }
}

// Shortest distance between two closed centerline segments, including interior crossings.
function side(a, b, p) {
    return Math.sign((b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0]));
}
function toSegment(p, a, b) {
    const x = b[0] - a[0], y = b[1] - a[1];
    const t = ((p[0] - a[0]) * x + (p[1] - a[1]) * y) / (x*x + y*y);
    const u = Math.max(0, Math.min(1, t));
    return distance(p, [a[0] + x*u, a[1] + y*u]);
}
function gap({a, b}, {a: c, b: d}) {
    if (side(a,b,c) * side(a,b,d) < 0 && side(c,d,a) * side(c,d,b) < 0) return 0;
    return Math.min(toSegment(c,a,b), toSegment(d,a,b), toSegment(a,c,d), toSegment(b,c,d));
}

const lengthMil = Object.create(null);
for (const [i, s] of segments.entries()) {
    check(point(s.a) && point(s.b) && Number.isFinite(s.width) && s.width > 0 &&
        Number.isInteger(s.layer) && typeof s.net === 'string', s.id + ': invalid line');
    const length = distance(s.a, s.b);
    check(length > 0, s.id + ': zero length');
    if (i < lines.length) lengthMil[s.net] = (lengthMil[s.net] ?? 0) + length;
    if (clearanceMil === undefined) continue;
    for (let j = 0; j < i; j++) {
        const t = segments[j];
        if (s.layer !== t.layer || (s.net && s.net === t.net)) continue;
        const edge = gap(s, t) - (s.width + t.width) / 2;
        if (edge <= 0 || edge + 1e-8 < clearanceMil) {
            issues.push({code: 'line_clearance', ids: [s.id, t.id], nets: [s.net, t.net],
                layer: s.layer, edgeMil: edge, requiredMil: clearanceMil});
        }
    }
}
return {unit: 'mil', clearanceMil: clearanceMil ?? null, planCount: plans.length,
    issues, lengthMil, pads, lines};
