const {project, page, ref} = __CLI__.args;
const current = async () => (await eda.dmt_Project.getCurrentProjectInfo())?.uuid;
if (!project || await current() !== project) throw Error('wrong project');
const boards = await eda.dmt_Board.getAllBoardsInfo();
const sch = boards.find(b => b.schematic?.page?.some(p => p.uuid === page))?.schematic;
const target = sch?.page.find(p => p.uuid === page);
if (!target || !ref) throw Error('check page and reference');
const control = eda.dmt_EditorControl;
const tab = await control.openDocument(page);
if (!tab || !await control.activateDocument(tab) || !await control.waitForDocumentReady(tab) ||
    !(await eda.sch_Document.waitForAllDocsConsistent())?.ok) throw Error('not ready');
async function guard() {
    if (await current() !== project ||
        (await eda.dmt_Schematic.getCurrentSchematicPageInfo())?.uuid !== page) throw Error('context changed');
}
await guard();
const matches = (await eda.sch_PrimitiveComponent.getAll()).filter(c => c.getState_Designator() === ref);
if (matches.length !== 1) throw Error('expected one component');
const result = await eda.sch_SourcePin.getGeometry({
    projectId: project, schematicName: sch.name, pageName: target.name,
    primitiveId: matches[0].getState_PrimitiveId()
});
await guard();
if (!result?.ok || !result.value?.length) throw Error(JSON.stringify(result?.error ?? 'no pins'));
return result.value.map(({pinNumber, x, y, side, direction}) => ({pinNumber, x, y, side, direction}));
