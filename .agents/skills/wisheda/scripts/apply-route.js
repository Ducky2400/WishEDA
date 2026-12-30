// Internal to local_route.py. Operate only on the disposable trial project.
const {project,pcb,patch} = __CLI__.args;
const L = eda.pcb_PrimitiveLine, V = eda.pcb_PrimitiveVia;
async function guard() {
    if (!project || !pcb || (await eda.dmt_Project.getCurrentProjectInfo())?.uuid !== project ||
        (await eda.dmt_Pcb.getCurrentPcbInfo())?.uuid !== pcb) throw Error('wrong context');
}
await guard();
const id = obj => obj.getState_PrimitiveId();
const lines = new Map((await L.getAll()).map(l => [id(l),l]));
const vias = new Map((await V.getAll()).map(v => [id(v),v]));
const net = patch.old[0].net;
for (const l of patch.old) {
    const t = lines.get(l.id);
    if (!t || t.getState_PrimitiveLock() !== false || t.getState_Net() !== net ||
        t.getState_Layer() !== l.layer || t.getState_LineWidth() !== l.width ||
        t.getState_StartX() !== l.a[0] || t.getState_StartY() !== l.a[1] ||
        t.getState_EndX() !== l.b[0] || t.getState_EndY() !== l.b[1]) throw Error('stale line');
}
for (const v of patch.vias) {
    const t = vias.get(v.id);
    if (!t || t.getState_PrimitiveLock() !== false || t.getState_Net() !== net ||
        t.getState_X() !== v.at[0] || t.getState_Y() !== v.at[1] || t.getState_ViaType() !== 0 ||
        t.getState_Diameter() !== v.diameter || t.getState_HoleDiameter() !== v.hole) throw Error('stale via');
}
await guard();
if (!await L.delete(patch.old.map(l => l.id))) throw Error('delete failed');
// A successful delete can leave old or re-split traces on the canvas.
await guard();
const removed = new Set(patch.old.map(l => l.id));
const remaining = await L.getAll();
if (remaining.length !== lines.size - removed.size ||
    remaining.some(l => removed.has(id(l)) || !lines.has(id(l)))) throw Error('delete readback mismatch');
for (const v of patch.vias) {
    const [x,y] = patch.move[v.id];
    await guard();
    if (!await V.modify(v.id,{x,y})) throw Error('via failed');
}
for (const l of patch.new) {
    await guard();
    if (!await L.create(net,l.layer,...l.a,...l.b,l.width)) throw Error('line failed');
}
await guard();
await eda.pcb_PrimitivePour.rebuildAllCopperRegions();
await guard();
if (!await eda.pcb_Document.save()) throw Error('save failed');
return true;
