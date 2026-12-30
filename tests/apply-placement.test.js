const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const AsyncFunction = (async () => {}).constructor;
const apply = new AsyncFunction('eda','__CLI__',fs.readFileSync(
    path.join(__dirname,'../.agents/skills/wisheda/scripts/apply-placement.js'),'utf8'));

function fixture(locked=false) {
    const edits = [];
    const c = {getState_Designator:()=> 'X',getState_PrimitiveLock:()=>locked,
        getState_PrimitiveId:()=> '1',getState_X:()=>1,getState_Y:()=>2,getState_Rotation:()=>90};
    const eda = {
        dmt_Project:{getCurrentProjectInfo:()=>({uuid:'a'})},
        dmt_Pcb:{getCurrentPcbInfo:()=>({uuid:'b'})},
        pcb_PrimitiveComponent:{getAll:()=>[c],modify:(id,pose)=>edits.push(pose)},
        pcb_PrimitiveLine:{getAll:()=>[]}, pcb_PrimitiveVia:{getAll:()=>[]},
        pcb_Document:{save:()=>true}
    };
    const run = (opts={}) => apply(eda,{args:{project:'a',pcb:'b',transforms:{X:[4,3,90]},...opts}});
    return {run,edits,eda};
}
test('apply affine offset about footprint origin',async()=>{
    const {run,edits} = fixture();
    assert.equal(await run(),1);
    assert.deepEqual(edits,[{x:2,y:4,rotation:180}]);
});
test('reject wrong context, locked components and existing copper before mutation',async()=>{
    await assert.rejects(fixture(true).run(),/fixed/);
    const {run,edits,eda} = fixture();
    await assert.rejects(run({pcb:'c'}),/context/);
    eda.pcb_PrimitiveVia.getAll = ()=>[{getState_Net:()=> 'V',getState_PrimitiveLock:()=>true}];
    await assert.rejects(run(),/protected/);
    await assert.rejects(run({unroute:true}),/protected/);
    assert.equal(edits.length,0);
});
