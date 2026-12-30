// Internal to placement_trial.py. Disposable offline copy only.
const {project,pcb,transforms,unroute} = __CLI__.args;
async function guard() {
    if (!project || !pcb || (await eda.dmt_Project.getCurrentProjectInfo())?.uuid !== project ||
        (await eda.dmt_Pcb.getCurrentPcbInfo())?.uuid !== pcb) throw Error('wrong context');
}
await guard();
const C = eda.pcb_PrimitiveComponent;
const id = p => p.getState_PrimitiveId();
const parts = await C.getAll();
const edits = Object.entries(transforms).map(([ref,[dx,dy,angle]]) => {
    const matches = parts.filter(c => c.getState_Designator() === ref);
    const c = matches[0];
    if (matches.length !== 1 || c.getState_PrimitiveLock() !== false) throw Error('fixed or ambiguous ' + ref);
    const a = angle * Math.PI / 180;
    const u = c.getState_X(), v = c.getState_Y();
    const x = dx + u*Math.cos(a) - v*Math.sin(a);
    const y = dy + u*Math.sin(a) + v*Math.cos(a);
    const rotation = (c.getState_Rotation() + angle) % 360;
    if (![x,y,rotation].every(Number.isFinite)) throw Error('invalid pose');
    return [id(c),{x,y,rotation}];
});
if (!edits.length) throw Error('no edits');
const removals = [];
for (const api of [eda.pcb_PrimitiveLine,eda.pcb_PrimitiveVia]) {
    const all = await api.getAll();
    if (!all.length) continue;
    if (unroute !== true || all.some(p => !p.getState_Net() || p.getState_PrimitiveLock() !== false ||
        (api === eda.pcb_PrimitiveLine && ![1,2].includes(p.getState_Layer()))))
        throw Error('existing or protected copper');
    removals.push([api,all.map(id)]);
}
for (const [api,ids] of removals) {
    await guard();
    if (!await api.delete(ids) || (await api.getAll()).length) throw Error('copper removal failed');
}
for (const [key,pose] of edits) {
    await guard();
    if (!await C.modify(key,pose)) throw Error('move failed');
}
await guard();
if (!await eda.pcb_Document.save()) throw Error('save failed');
return edits.length;
