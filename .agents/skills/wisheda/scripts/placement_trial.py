"""Materialize one placement in a fresh offline copy and verify after reopening."""
import argparse
import base64
from collections import defaultdict
import json
import io
import zipfile
from pathlib import Path
import shutil

import floorplan
from local_route import inputs, inventory, invoke, opened, read, require, save, cli
from routing import number, point


def silk_review(snapshot, actual, plan):
    """Top text bounds against other text, projected part envelopes and board."""
    obstacles = [(ref,list(map(point,box))) for ref,box in actual["boxes"].items()]
    lo,hi = floorplan.rect(plan["board"])
    issues = []
    for s in snapshot["silk"]:
        if s["layer"] != 3:
            continue
        box = s["box"]
        if not box:
            issues.append([s["text"],"missing_box"])
            continue
        a,b = floorplan.rect([box[k] for k in ("minX","minY","maxX","maxY")])
        if a.real < lo.real or a.imag < lo.imag or b.real > hi.real or b.imag > hi.imag:
            issues.append([s["text"],"outside_board"])
        for name,other in obstacles:
            if floorplan.conflict([a,b],other,0):
                issues.append([s["text"],name])
        obstacles.append(("text:"+s["text"],[a,b]))
    return issues


def validate_legends(items, snapshot):
    for item in items:
        require(set(item) in ({"text","at","size","width"},{"text","at","size","width","pin"}),
                "invalid legend fields")
        require(isinstance(item["text"],str) and item["text"].strip() and
                all(number(item[k]) and item[k]>0 for k in ("size","width")), "invalid text or size")
        point(item["at"])
        if "pin" in item:
            ref,pin,net = item["pin"]
            nets = [p["net"] for p in snapshot["pads"] if (p["ref"],p["pin"]) == (ref,pin)]
            require(net and nets == [net], f"legend pin mismatch {ref}.{pin}")


def verify(before, after, transforms, tolerance=0.1):
    require(not after["lines"] and not after["vias"], "unexpected copper")
    targets = defaultdict(list)
    for p in before["pads"]:
        dx, dy, angle = transforms.get(p["ref"], (0,0,0))
        at = point(p["at"]) * (1j ** (angle // 90)) + complex(dx,dy)
        targets[p["ref"],p["pin"],p["net"],p["layer"]].append(at)
    errors = []
    for p in after["pads"]:
        key = p["ref"],p["pin"],p["net"],p["layer"]
        choices = targets[key]
        require(choices, f"unexpected pad {key}")
        at = point(p["at"])
        nearest = min(choices, key=lambda z: abs(z-at))
        delta = abs(nearest-at)
        require(delta <= tolerance, f"pad mismatch {key}: {delta} mil")
        errors.append(delta)
        choices.remove(nearest)
    require(errors and not any(targets.values()), "missing pads")
    return max(errors)


def placement_errors(audit):
    layout = audit["layout"]
    errors = [group["name"] for group in layout["details"] if group["name"] != "Connection Error"]
    if not layout["strict"] and not layout["details"]:
        errors.append("unknown DRC failure")
    return errors


def attempt(args, source, out, plan, baseline):
    out.mkdir()
    entry = out / "trial" / source.name
    shutil.copytree(source.parent, entry.parent)
    require(inventory(entry.parent) == baseline, "copy changed")
    transforms = {}
    with opened(entry, plan["pcb"]) as (session, identity):
        before = invoke(session, "geometry.js", dict(**identity,routing=True))
        save(out/"before.json", before)
        comparison = floorplan.compare(before,plan)
        save(out/"comparison.json",comparison)
        require(args.case in comparison["ranked"], "ineligible case")
        floorplan.evaluate(before,plan,plan["cases"][args.case],transforms)
        labels = read(args.labels)[args.case] if args.labels else {}
        for pos in labels.values():
            point(pos)
        legends = read(args.legends)[args.case] if args.legends else []
        validate_legends(legends,before)
        invoke(session,"apply-placement.js",dict(**identity,transforms=transforms,labels=labels,
                                                legends=legends,unroute=args.unroute_copy))
    with opened(entry, plan["pcb"]) as (session, reopened):
        require(reopened == identity, "identity changed")
        after = invoke(session,"geometry.js",dict(**identity,routing=True))
        save(out/"after.json",after)
        error = verify(before,after,transforms)
        validate_legends(legends,after)
        for item in legends:
            require(any(s["layer"] == 3 and s["text"] == item["text"] and
                        s["box"]["minX"] <= item["at"][0] <= s["box"]["maxX"] and
                        s["box"]["minY"] <= item["at"][1] <= s["box"]["maxY"]
                        for s in after["silk"]), "missing legend at target")
        for ref,pos in labels.items():
            box, = [s["box"] for s in after["silk"] if s["text"] == ref and s["layer"] == 3]
            center = complex(box["minX"]+box["maxX"],box["minY"]+box["maxY"])/2
            require(abs(center-point(pos)) <= 0.2, f"label mismatch {ref}: {center}")
        actual = floorplan.evaluate(after,plan,{})
        save(out/"actual.json",actual)
        require(not actual["issues"], "reopened placement violates constraints")
        audit = invoke(session,"audit.js",dict(**identity,expected=read(args.expected)))
        save(out/"audit.json",audit)
        require(not audit["intentDifferences"] and not audit["differences"], "netlist changed")
        pdf = cli("invoke","--session",session,"--timeout","120000","--code",
                  "const f=await eda.pcb_ManufactureData.getPdfFile('placement','merged');"
                  "return await new Promise((ok,no)=>{const r=new FileReader();"
                  "r.onload=()=>ok(r.result.split(',')[1]);r.onerror=no;r.readAsDataURL(f)})")
        data = base64.b64decode(pdf,validate=True)
        files = {}
        if data.startswith(b"PK"):
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                for i,item in enumerate(archive.infolist()):
                    if item.filename.lower().endswith(".pdf"):
                        content = archive.read(item)
                        require(content.startswith(b"%PDF"), "invalid PDF")
                        name = f"board-{i}.pdf"
                        (out/name).write_bytes(content)
                        files[name] = item.filename
        else:
            require(data.startswith(b"%PDF"), "invalid board PDF")
            (out/"board.pdf").write_bytes(data)
            files["board.pdf"] = "board.pdf"
        require(files, "no board PDF")
        save(out/"exports.json",files)
    require(inventory(source.parent) == baseline, "source changed")
    errors = placement_errors(audit)
    return dict(case=args.case, status="reject" if errors else "review", maxPadErrorMil=error,
                silkReview=silk_review(after,actual,plan),
                placementErrors=errors,
                blockers=audit["blockers"],ratlines=audit["ratlines"],pending=actual["pending"])


def trial(args):
    source, out, plan, baseline = inputs(args)
    history = []
    for i,name in enumerate(args.cases):
        folder = out / f"case-{i+1}"
        try:
            result = attempt(argparse.Namespace(**vars(args),case=name),source,folder,plan,baseline)
        except Exception as exc:
            save(out/"failure.json",dict(case=name,error=str(exc),sourceUnchanged=inventory(source.parent)==baseline))
            raise
        history.append(result)
        save(folder/"review.json",result)
        if result["status"] == "review":
            return dict(status="review",folder=folder.name,history=history)
    return dict(status="rollback",history=history)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("source","plan","expected","out"):
        parser.add_argument(name,type=Path)
    parser.add_argument("cases",nargs="+")
    parser.add_argument("--unroute-copy",action="store_true")
    parser.add_argument("--labels",type=Path)
    parser.add_argument("--legends",type=Path)
    parser.set_defaults(rules=None,brief=None)
    args = parser.parse_args()
    result = trial(args)
    save(args.out/"review.json",result)
    print(json.dumps(result))
    raise SystemExit(int(result["status"] != "review"))
