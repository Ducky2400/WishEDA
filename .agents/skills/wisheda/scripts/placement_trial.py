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
from routing import point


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
        invoke(session,"apply-placement.js",dict(**identity,transforms=transforms,unroute=args.unroute_copy))
    with opened(entry, plan["pcb"]) as (session, reopened):
        require(reopened == identity, "identity changed")
        after = invoke(session,"geometry.js",dict(**identity,routing=True))
        save(out/"after.json",after)
        error = verify(before,after,transforms)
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
    parser.set_defaults(rules=None,brief=None)
    args = parser.parse_args()
    result = trial(args)
    save(args.out/"review.json",result)
    print(json.dumps(result))
    raise SystemExit(int(result["status"] != "review"))
