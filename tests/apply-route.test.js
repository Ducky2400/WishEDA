const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const AsyncFunction = (async () => {}).constructor;
const apply = new AsyncFunction('eda','__CLI__',fs.readFileSync(
    path.join(__dirname,'../.agents/skills/wisheda/scripts/apply-route.js'),'utf8'));

test('stop before creating or saving if a successful delete left old copper', async () => {
    const line = {id:'old',net:'N',layer:1,width:4,a:[0,0],b:[10,0]};
    const fields = {PrimitiveId:'old',PrimitiveLock:false,Net:'N',Layer:1,LineWidth:4,
        StartX:0,StartY:0,EndX:10,EndY:0};
    const old = Object.fromEntries(Object.entries(fields).map(([k,v])=>['getState_'+k,()=>v]));
    let writes = 0;
    const eda = {
        dmt_Project:{getCurrentProjectInfo:()=>({uuid:'project'})},
        dmt_Pcb:{getCurrentPcbInfo:()=>({uuid:'pcb'})},
        pcb_PrimitiveLine:{getAll:()=>[old],delete:()=>true,create:()=>++writes},
        pcb_PrimitiveVia:{getAll:()=>[]},
        pcb_Document:{save:()=>++writes}
    };
    const patch = {old:[line],vias:[],new:[line]};
    await assert.rejects(apply(eda,{args:{project:'project',pcb:'pcb',patch}}),/delete readback/);
    assert.equal(writes,0);
});
