const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const AsyncFunction = (async () => {}).constructor;
const guide = fs.readFileSync(path.join(__dirname, '../.agents/skills/wisheda/references/first-sheet.md'), 'utf8');
const blocks = Object.fromEntries([...guide.matchAll(/```js\r?\n\/\/ (\w+)\r?\n([\s\S]*?)```/g)]
    .map(m => [m[1], m[2]]));
const compile = names => new AsyncFunction('eda', '__CLI__', ['head', ...names.split(' ')].map(k => {
    assert.ok(blocks[k], k);
    return blocks[k];
}).join('\n'));
const ok = value => ({ok:true, value});
const part = {supplierId:'C1', model:'M', footprint:'F', designator:'R1', x:10, y:20, rotation:0};
function editor() {
    const placed = [], wires = [], notes = [];
    const props = {Designator:'R1', 'Supplier Part':'C1', 'Manufacturer Part':'M',
        Footprint:'internal', FootprintName:'F'};
    return {
        dmt_Project:{getCurrentProjectInfo:()=>({uuid:'p'})},
        dmt_Board:{getAllBoardsInfo:()=>[{schematic:{name:'sch',page:[{uuid:'s',name:'P1'}]}}]},
        dmt_EditorControl:{openDocument:id=>id, activateDocument:()=>true, waitForDocumentReady:()=>true},
        dmt_Schematic:{getCurrentSchematicPageInfo:()=>({uuid:'s'})},
        sch_Document:{waitForAllDocsConsistent:()=>ok(), save:()=>true},
        sch_SourceDocument:{waitForPersistReady:()=>ok()},
        lib_LibrariesList:{getSystemLibraryUuid:()=>'lib'},
        lib_Device:{searchByProperties:()=>[
            {name:'wrong',otherProperty:{'Supplier Part':'C1'},footprint:{name:'F'}},
            {name:'right',otherProperty:props,footprint:{name:'F'},symbol:{uuid:'symbol'}}
        ]},
        lib_Symbol:{getGeometry:()=>({pins:[{pinNumber:'1'}]})},
        sch_PrimitiveComponent:{getAll:()=>placed},
        sch_SourcePrimitiveComponent:{add:({name,designator})=>{
            assert.equal(name,'right');
            placed.push({getState_Designator:()=>designator});
            return ok({primitiveId:'c'});
        }},
        sch_SourcePin:{getGeometry:()=>ok([{pinNumber:'1'}])},
        sch_Netlist:{getNetlist:()=>JSON.stringify({components:placed.map(()=>({props,pinInfoMap:{1:{net:''}}}))})},
        sch_PrimitiveWire:{getAll:()=>wires},
        sch_SourcePrimitiveWire:{add:({net,line})=>{wires.push({getState_Net:()=>net,getState_Line:()=>line});return ok();}},
        sch_PrimitiveText:{getAll:()=>notes},
        sch_SourcePrimitiveText:{add:({x,y,text})=>{
            notes.push({getState_X:()=>x,getState_Y:()=>y,getState_Content:()=>text});
            return ok();
        }}
    };
}
const run = (e, names, input = {}) => compile(names)(e,{args:{project:'p',page:'s',input}});
test('guide selects by manufacturer and reads footprint name after placement', async () => {
    const e = editor();
    assert.equal((await run(e,'candidate view',part)).name,'right');
    await run(e,'candidate place',part);
    assert.equal((await run(e,'snap')).parts[0][2],'F');
    await assert.rejects(run(e,'candidate place',part), /reference in use/);
    assert.equal((await run(e,'snap')).parts.length,1);
});
test('post-write failure can be inspected without repeating the operation', async () => {
    const e = editor();
    e.sch_SourcePin.getGeometry = () => ({ok:false,error:'pin unavailable'});
    await assert.rejects(run(e,'candidate place',part), /pin unavailable/);
    assert.equal((await run(e,'snap')).parts.length,1);
});
test('wire refuses diagonals and stale count, notes survive save', async () => {
    const e = editor();
    const wire = {net:'A', line:[0,0,1,0], wireCountBefore:0};
    await assert.rejects(run(e,'wire snap',{...wire,line:[0,0,1,1]}), /orthogonal/);
    assert.equal((await run(e,'wire snap',wire)).wires.length,1);
    await assert.rejects(run(e,'wire snap',wire), /refresh snapshot/);
    const note = {x:2,y:5,text:'Input'};
    assert.equal(await run(e,'note',note),true);
    await assert.rejects(run(e,'note',note), /occupied/);
    assert.deepEqual(await run(e,'save notes'),[[2,5,'Input']]);
});
test('context change and ambiguous parts block placement', async () => {
    const e = editor();
    const list = e.lib_Device.searchByProperties();
    e.lib_Device.searchByProperties = () => [list[1],list[1]];
    await assert.rejects(run(e,'candidate place',part), /check model/);
    e.lib_Device.searchByProperties = () => list;
    e.lib_Symbol.getGeometry = () => {
        e.dmt_Schematic.getCurrentSchematicPageInfo = () => ({uuid:'other'});
        return {pins:[{}]};
    };
    await assert.rejects(run(e,'candidate place',part), /wrong context/);
    assert.equal(e.sch_PrimitiveComponent.getAll().length,0);
});
test('standalone creation refuses a session containing a project', async () => {
    const create = new AsyncFunction('eda', blocks.create);
    const e = editor();
    await assert.rejects(create(e), /not empty/);
    e.dmt_Project.getCurrentProjectInfo = () => null;
    e.dmt_Project.createProject = (...args) => {
        assert.equal(args[6], 'eprj3');
        return 'new';
    };
    assert.equal((await create(e))[1], 'new');
});
