const {project, page} = __CLI__.args;
const current = async () => (await eda.dmt_Project.getCurrentProjectInfo())?.uuid;
if (!project || await current() !== project) throw Error('wrong project');
const boards = await eda.dmt_Board.getAllBoardsInfo();
const sch = boards.find(b => b.schematic?.page?.some(p => p.uuid === page))?.schematic;
const target = sch?.page.find(p => p.uuid === page);
if (!target || !page) throw Error('check page');
const control = eda.dmt_EditorControl;
const tab = await control.openDocument(page);
if (!tab || !await control.activateDocument(tab) || !await control.waitForDocumentReady(tab) ||
    !(await eda.sch_Document.waitForAllDocsConsistent())?.ok) throw Error('not ready');
async function guard() {
    if (await current() !== project ||
        (await eda.dmt_Schematic.getCurrentSchematicPageInfo())?.uuid !== page) throw Error('context changed');
}
await guard();
// Advisory only. All coordinates use the schematic editor's native units.
const issues = [], bodies = [], pins = [], labels = [], segments = [];
const flags = [];
const coverage = {components: 0, pinExits: 0, skipped: []};
const id = item => item.getState_PrimitiveId();
const validBox = b => b && [b.minX,b.minY,b.maxX,b.maxY].every(Number.isFinite)
    && b.maxX > b.minX && b.maxY > b.minY;
const components = await eda.sch_PrimitiveComponent.getAll();
const sheets = components.filter(c => c.getState_ComponentType?.() === 'sheet');
const frame = sheets.length === 1 ? await eda.sch_Primitive.getPrimitivesBBox([id(sheets[0])]) : null;
coverage.frame = validBox(frame) ? frame : null;
for (const c of components) {
    if (sheets.includes(c)) continue;
    if (c.getState_ComponentType?.() === 'netflag') {
        const x = c.getState_X(), y = c.getState_Y(), net = c.getState_Name();
        if (!Number.isFinite(x) || !Number.isFinite(y) || typeof net !== 'string' || !net.trim())
            coverage.skipped.push({id:id(c),reason:'netflag_geometry'});
        else flags.push({id:id(c),net,x,y});
        continue;
    }
    const ref = c.getState_Designator();
    if (!ref) continue;
    const r = await eda.sch_SourcePin.getGeometry({
        projectId: project, schematicName: sch.name, pageName: target.name, primitiveId: id(c)
    });
    if (!r?.ok || !Array.isArray(r.value)) throw Error('missing pin geometry: ' + ref);
    let geometry = r.value;
    // Some legacy library symbols return an empty SourcePin list in 4.1.148.
    // ComponentPin exposes the electrical endpoint but not the symbol body.
    if (!geometry.length) {
        const live = await eda.sch_PrimitiveComponent.getAllPinsByPrimitiveId(id(c));
        if (!live?.length) throw Error('missing pin geometry: ' + ref);
        const sides = {0:'right', 90:'top', 180:'left', 270:'bottom'};
        geometry = live.map(pin => {
            const side = sides[(pin.getState_Rotation() % 360 + 360) % 360];
            const pinNumber = pin.getState_PinNumber();
            if (!side || !pinNumber) throw Error('bad component pin: ' + ref);
            return {pinNumber, x:pin.getState_X(), y:pin.getState_Y(), side};
        });
    }
    const box = geometry[0].bodyBBox;
    if (validBox(box)) bodies.push({ref, box});
    else coverage.skipped.push({ref, reason: 'body_bbox'});
    coverage.components++;
    for (const {pinNumber, x, y, side} of geometry) {
        if (![x,y].every(Number.isFinite)) throw Error('bad pin: ' + ref);
        pins.push({ref, pin: pinNumber, x, y, side});
    }
}

for (const w of await eda.sch_PrimitiveWire.getAll()) {
    const line = w.getState_Line();
    if (!Array.isArray(line) || !line.length) {
        coverage.skipped.push({wire: id(w), reason: 'segment_format'});
        continue;
    }
    for (const group of Array.isArray(line[0]) ? line : [line]) {
        if (!Array.isArray(group) || !group.length || group.length % 4 || !group.every(Number.isFinite)) {
            coverage.skipped.push({wire: id(w), reason: 'segment_format'});
            continue;
        }
        for (let i = 0; i < group.length; i += 4) {
            const [x,y,u,v] = group.slice(i,i+4);
            segments.push({wire: id(w), net: w.getState_Net(), x,y,u,v});
        }
    }
}

async function label(t, kind, value) {
    const box = await eda.sch_Primitive.getPrimitivesBBox([id(t)]);
    if (!validBox(box)) coverage.skipped.push({id: id(t), reason: 'text_bbox'});
    else labels.push({id: id(t), kind, value, box});
}
for (const a of await eda.sch_PrimitiveAttribute.getAll()) {
    const key = a.getState_Key();
    const text = [a.getState_KeyVisible() ? key : '', a.getState_ValueVisible() ? a.getState_Value() : '']
        .filter(Boolean).join(' ');
    if (text) await label(a, key, text);
}
for (const t of await eda.sch_PrimitiveText.getAll()) {
    if (t.getState_Content()) await label(t, 'Text', t.getState_Content());
}
await guard();
Object.assign(coverage, {pins: pins.length, segments: segments.length, labels: labels.length});
const eps = 1e-6;
// Count visibly isolated pin leads, regardless of electrical connections by net name.
function onLine({x, y}, {x:a, y:b, u, v}) {
    return x >= Math.min(a,u)-eps && x <= Math.max(a,u)+eps &&
        y >= Math.min(b,v)-eps && y <= Math.max(b,v)+eps &&
        Math.abs((x-a)*(v-b) - (y-b)*(u-a)) <= eps;
}
// Anchor checks are geometric. A flag may itself name an otherwise unnamed wire.
coverage.netFlags = flags.map(flag => {
    const atPin = pins.some(p=>p.x === flag.x && p.y === flag.y);
    const touching = segments.filter(s=>(s.x !== s.u || s.y !== s.v) && onLine(flag,s));
    const nets = [...new Set(touching.map(s=>s.net).filter(Boolean))];
    const item = {...flag,atPin,nets};
    if (!atPin && !touching.length) issues.push({code:'flag_detached',...item});
    else if (nets.some(n=>n !== flag.net)) issues.push({code:'flag_net_review',...item});
    return item;
});
function isolated(line) {
    const end = {x:line.u, y:line.v};
    if (line.x === end.x && line.y === end.y) return false;
    const hits = pins.filter(p => onLine(p, line));
    if (hits.length !== 1 || ![line, end].some(p => hits[0].x === p.x && hits[0].y === p.y))
        return false;
    return !segments.some(s => s !== line && (onLine(line, s) || onLine(end, s) ||
        onLine(s, line) || onLine({x:s.u, y:s.v}, line)));
}
coverage.isolatedLeads = segments.filter(isolated).length;
// Trace visible wires only. A net name cannot bridge a gap on the page.
if (__CLI__.args.paths !== undefined) {
    const paths = __CLI__.args.paths;
    if (!Array.isArray(paths) || !paths.length) throw Error('expected pin paths');
    function terminal(key) {
        if (!Array.isArray(key) || key.length !== 2 || !key.every(s=>typeof s==='string' && s.trim()))
            throw Error('expected [ref,pin]');
        const matches = pins.filter(p=>p.ref === key[0] && String(p.pin) === key[1]);
        if (matches.length !== 1) throw Error('unknown or ambiguous pin ' + key);
        return matches[0];
    }
    const touches = (a,b) => onLine(a,b) || onLine({x:a.u,y:a.v},b);
    coverage.paths = paths.map(row => {
        if (!Array.isArray(row) || row.length !== 3 || typeof row[2] !== 'string' || !row[2].trim())
            throw Error('expected [from,to,net]');
        const [from,to,net] = row;
        const a = terminal(from), b = terminal(to);
        if (a.x === b.x && a.y === b.y) throw Error('coincident terminals');
        const lines = segments.filter(s=>s.net === net && (s.x === s.u || s.y === s.v) &&
            (s.x !== s.u || s.y !== s.v));
        const seen = new Set(lines.filter(s=>onLine(a,s)));
        for (const s of seen) {
            for (const next of lines)
                if (!seen.has(next) && (touches(s,next) || touches(next,s))) seen.add(next);
        }
        const visible = [...seen].some(s=>onLine(b,s));
        if (!visible) issues.push({code:'path_gap',from,to,net});
        return {from,to,net,visible};
    });
}
if (coverage.components > 1 && segments.length && coverage.isolatedLeads === segments.length)
    issues.push({code:'only_isolated_leads', count:segments.length});
if (coverage.frame) {
    for (const item of [...labels, ...bodies]) {
        const b = item.box;
        if (b.minX < frame.minX-eps || b.minY < frame.minY-eps ||
            b.maxX > frame.maxX+eps || b.maxY > frame.maxY+eps)
            issues.push({code:'outside_frame', item});
    }
}
function overlap(a, b) {
    return Math.min(a.maxX,b.maxX) - Math.max(a.minX,b.minX) > eps &&
        Math.min(a.maxY,b.maxY) - Math.max(a.minY,b.minY) > eps;
}
// Functional ownership is an independent design decision supplied by the agent.
if (__CLI__.args.blocks !== undefined) {
    const blocks = __CLI__.args.blocks;
    if (!blocks || typeof blocks !== 'object' || Array.isArray(blocks) || !Object.keys(blocks).length)
        throw Error('expected named blocks');
    const remaining = new Map(bodies.map(b => [b.ref,b.box]));
    if (remaining.size !== coverage.components) throw Error('missing body or duplicate designator');
    coverage.blocks = [];
    for (const [name,refs] of Object.entries(blocks)) {
        if (!name.trim() || !Array.isArray(refs) || !refs.length) throw Error('empty block');
        const boxes = refs.map(ref => {
            const box = remaining.get(ref);
            if (!box) throw Error('unknown or repeated block member: ' + ref);
            remaining.delete(ref);
            return box;
        });
        const box = {};
        for (const key of ['minX','minY','maxX','maxY'])
            box[key] = Math[key.slice(0,3)](...boxes.map(b => b[key]));
        for (const other of coverage.blocks)
            if (overlap(box, other.box)) issues.push({code:'block_overlap', blocks:[name,other.name]});
        coverage.blocks.push({name, refs, box});
    }
    if (remaining.size) throw Error('unassigned: ' + [...remaining.keys()].join(', '));
}
for (const [i, a] of labels.entries()) {
    for (let j = 0; j < i; j++) {
        const b = labels[j];
        if (overlap(a.box,b.box)) issues.push({code:'text_overlap', a, b});
    }
    if (a.kind === 'Pin Name' || a.kind === 'Pin Number') continue;
    for (const {ref, box} of bodies) {
        if (overlap(a.box, box)) issues.push({code:'text_body', ref, label:a});
    }
}

const out = {left:[-1,0], right:[1,0], top:[0,1], bottom:[0,-1]};
for (const p of pins) {
    const dir = out[p.side];
    if (!Array.isArray(dir)) {
        coverage.skipped.push({ref:p.ref, pin:p.pin, reason:'pin_side'});
        continue;
    }
    const ends = [];
    for (const {x,y,u,v} of segments) {
        if (x === p.x && y === p.y) ends.push([u,v]);
        if (u === p.x && v === p.y) ends.push([x,y]);
    }
    if (!ends.length) continue;
    coverage.pinExits++;
    if (!ends.some(([x,y]) => {
        const dx = x-p.x, dy = y-p.y;
        return dx*dir[0] + dy*dir[1] > 0 && dx*dir[1] === dy*dir[0];
    })) issues.push({code:'pin_exit', ...p, ends});
}
for (const line of segments) {
    const {x,y,u,v} = line;
    if (x !== u && y !== v) {
        issues.push({code:'diagonal', ...line});
        continue;
    }
    const bounds = {minX: Math.min(x,u), maxX: Math.max(x,u), minY: Math.min(y,v), maxY: Math.max(y,v)};
    for (const {ref,box} of bodies) {
        if (bounds.minX < box.maxX-eps && bounds.maxX > box.minX+eps &&
            bounds.minY < box.maxY-eps && bounds.maxY > box.minY+eps) {
            issues.push({code:'wire_body', ref, ...line});
        }
    }
}
const hints = {
    flag_detached: '网络符号锚点未接触已读导线或引脚，放大检查真实连接点和网表。',
    flag_net_review: '符号与接触线段的网名不同，复查自动网名、交叉点和电源域。禁止直接批量改名。',
    path_gap: '检查块内指定引脚之间的连续正交导线及网名。对照原生网表，单独核实分支节点。',
    block_overlap: '功能块主体外接框交叠，核对散落成员、交错分区和主信号方向。异形分区可人工说明。',
    only_isolated_leads: '全页已识别线段都是独立引线。整页追踪主链，块内相邻器件优先直接连线，保留合理跨区网名。单独核对网表。',
    outside_frame: '按图框边界核对器件和标注。移动导线后单独确认网络名位置。',
    text_overlap: '放大核对字形。优先移动位号或网络名，保留脚号。',
    text_body: '对照图像核实符号实际边界和文字留白。',
    pin_exit: '沿 side 方向先引出，再转弯。检查分支端点。',
    diagonal: '确认斜线是否有意保留，调整折点后重查网表。',
    wire_body: '检查穿过的符号，绕行后核对两端和分支网络。'
};
return {coverage, issues, hints: Object.fromEntries([...new Set(issues.map(i => i.code))].map(k => [k, hints[k]]))};
