"""Collect reproducible stage evidence on a fresh, unedited folder-project copy."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import shutil
import sys

import check
import format_report
import placement
import routing
from local_route import cli, inventory, invoke, opened, read, require, save
from placement_trial import export_board, placement_errors


def assess(stage, audit, drawing, formats, ports=None, route=None, *, unrouted=False):
    """Keep automation, publication, visual judgment and physical validation distinct."""
    board = stage != "schematic"
    r = audit["report"]
    require(audit["stage"] == r["scope"] == ("board" if board else "schematic"), "wrong audit scope")
    require(len(formats) == (2 if board else 1), "missing format evidence")
    blockers = list(r["blockers"])
    missing, review, later = [], ["intent_independence", "schematic_visual", "parts_and_nc"], []
    if audit.get("design") is None:
        missing.append("design_rules")
    else:
        design = audit["design"]
        if design["stages"][0].get("unreferencedPins"):
            review.append("coverage:unreferencedPins")
        review.extend("manual:" + key for key in design["manual"])
        review.extend("coverage:" + key for key, rules in design["coverage"].items() if not rules)
        later.extend(design["stages"][-1]["deferred"])
    coverage = drawing["coverage"]
    if coverage["components"] != audit["expected"]["components"] or coverage["pins"] != r["uniquePins"]:
        missing.append("drawing_coverage")
    for field in ("frame", "blocks", "paths"):
        if not coverage.get(field):
            review.append("drawing:" + field)
    if coverage["skipped"]:
        missing.append("drawing_skipped")
    issues = sorted({i["code"] for i in drawing["issues"]})
    review.extend("drawing:" + code for code in issues)
    if board:
        review.extend(["assembly_and_access", "pcb_visual", "return_paths"])
        if ports is None:
            review.append("edge_ports_unchecked")
        else:
            review.extend(ports["manual"])
            for port in ports["ports"]:
                for problem in port["problems"]:
                    target = missing if problem == "inset_unverified" else blockers
                    target.append(port["ref"] + ":" + problem)
        if stage == "placement":
            # Never rewrite the raw DRC. Only an unrouted placement can defer connectivity.
            if unrouted and not placement_errors(r):
                for code in ("pcb_drc", "ratlines"):
                    if code in blockers:
                        blockers.remove(code)
                        later.append(code)
        else:
            require(route is not None, "missing routing review")
            if route["skipped"] or not route["coverage"]["lines"]:
                missing.append("routing_coverage")
            if route["issues"]:
                review.append("routing_advisories")
    format_errors = {Path(f["file"]).suffix.lower(): f["summary"]["error"] for f in formats}
    require(set(format_errors) == ({".esch2",".epcb2"} if board else {".esch2"}), "wrong format scope")
    failed_formats = [suffix for suffix, count in format_errors.items() if count]
    if any(f["summary"]["warning"] or f["omitted"] for f in formats):
        review.append("format_details")
    status = "blocked" if blockers or failed_formats else "incomplete" if missing else "review"
    return dict(stage=stage, status=status, stageBlockers=blockers, formatBlockers=failed_formats,
                missing=missing, review=review, later=later,
                schematicStrict=r["schematic"]["strict"], intentDifferences=len(r["intentDifferences"]),
                pcbStrict=r["layout"]["strict"] if board else None,
                ratlines=r["ratlines"] if board else None,
                netlistDifferences=len(r["differences"]) if board else None,
                formatErrors=format_errors,
                manufacturing="not_checked", physical="not_checked")


def input_paths(args):
    supplied = {key: getattr(args, key) for key in ("expected", "rules", "brief", "blocks", "paths", "ports")}
    require(bool(args.rules) == bool(args.brief), "supply --rules and --brief together")
    if not args.rules and args.expected.with_name("rules.json").is_file():
        for key in ("rules", "brief"):
            supplied[key] = args.expected.with_name(key + ".json")
    return {key + ".json": path for key, path in supplied.items() if path}


def freeze(args, folder):
    """Preserve the exact inputs used by check.py, including auto-discovered rules."""
    paths = input_paths(args)
    folder.mkdir()
    for name, path in paths.items():
        shutil.copyfile(path, folder / name)
    return inventory(folder)


def project_entry(args):
    board = args.stage != "schematic"
    require(bool(args.pcb) == board and (board or not args.ports), "use --pcb only for placement and board")
    source = args.source.resolve(strict=True)
    root = source.parent
    require(source.suffix.lower() == ".eprj3" and len(list(root.glob("*.eprj3"))) == 1
            and source.is_file() and (root/"sch").is_dir(), "expected a dedicated folder project")
    return source


def fingerprints(files):
    return {name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in files.items()}


def compare(args):
    """Check an existing run against today's saved files, without opening an editor."""
    source, run = project_entry(args), args.compare
    record = read(run / "manifest.json")
    evidence = record.get("evidence", {})
    require(isinstance(evidence, dict) and "summary.json" in evidence,
            "missing or invalid evidence inventory, repeat verification")
    reports = {p.name: p for p in run.iterdir() if p.name in evidence and p.is_file() and not p.is_symlink()}
    require(fingerprints(reports) == evidence and
            inventory(run / "inputs") == record["inputs"] and
            inventory(run / "project") == record["project"], "saved run changed, repeat verification")
    summary = read(run / "summary.json")
    require(summary["status"] in ("review", "blocked", "incomplete"), "invalid stage result")
    changed = []
    if summary["stage"] != args.stage or record["identity"]["pcb"] != args.pcb:
        changed.append("scope")
    if source.name != record["entry"] or inventory(source.parent) != record["project"]:
        changed.append("project")
    current = fingerprints(input_paths(args))
    previous = record["inputs"]
    changed.extend(sorted(k for k in current.keys() | previous.keys() if current.get(k) != previous.get(k)))
    return dict(stage=args.stage, status="stale" if changed else summary["status"], changed=changed,
                previousStatus=summary["status"], offline=True)


def capture(args):
    board = args.stage != "schematic"
    source = project_entry(args)
    root, out = source.parent, args.out.resolve()
    require(not out.is_relative_to(root), "output must be outside the source")
    baseline = inventory(root)
    out.mkdir(parents=True, exist_ok=False)
    inputs = out / "inputs"
    specs = freeze(args, inputs)
    project = out / "project"
    shutil.copytree(root, project)
    require(inventory(project) == baseline, "project copy differs")
    sources = []
    for subdir, pattern in [("sch", "*.esch2")] + ([("pcb", "*.epcb2")] if board else []):
        files = list((project / subdir).rglob(pattern))
        require(len(files) == 1, f"need exactly one {pattern}")
        sources.append(files[0])
    ports = route = None
    unrouted = False
    with opened(project / source.name, args.pcb, page_only=not board) as (session, identity):
        _, audit = check.run(argparse.Namespace(stage="board" if board else "schematic",
                           expected=inputs/"expected.json", session=session, project=identity["project"]))
        save(out/"audit.json", audit)
        page = cli("invoke", "--session", session, "--code",
                   "return (await eda.dmt_Board.getAllBoardsInfo())[0].schematic.page[0].uuid")
        require(page and page == audit["report"]["overlap"]["pageUuid"], "page identity changed")
        params = dict(project=identity["project"], page=page)
        for key in ("blocks", "paths"):
            if (inputs / (key+".json")).is_file():
                params[key] = read(inputs / (key+".json"))
        drawing = invoke(session, "readability.js", params)
        save(out/"drawing.json", drawing)
        png = cli("invoke", "--session", session, "--timeout", "120000", "--code",
                  "const f=await eda.sch_ManufactureData.getPngFile('sheet',{width:2400});"
                  "return await new Promise((ok,no)=>{const r=new FileReader();"
                  "r.onload=()=>ok(r.result.split(',')[1]);r.onerror=no;r.readAsDataURL(f)})")
        data = base64.b64decode(png, validate=True)
        require(data.startswith(b"\x89PNG\r\n\x1a\n"), "invalid sheet PNG")
        (out/"sheet.png").write_bytes(data)
        if board:
            geometry = invoke(session, "geometry.js", dict(**identity, routing=True))
            unrouted = not geometry["lines"] and not geometry["vias"]
            save(out/"geometry.json", geometry)
            if args.ports:
                ports = placement.inspect(geometry, read(inputs/"ports.json"))
                save(out/"ports-report.json", ports)
            if args.stage == "board":
                route = routing.review(geometry, routing.defaults())
                save(out/"routing.json", route)
            export_board(session, out)
    formats = []
    for path in sources:
        value = cli("format", "validate", "--file", str(path), "--max-problems", "5000")
        formats.append(dict(file=str(path.relative_to(project)), **format_report.summarize(value)))
    save(out/"formats.json", formats)
    require(inventory(project) == baseline == inventory(root), "project changed during verification")
    require(inventory(inputs) == specs == fingerprints(input_paths(args)), "verification inputs changed")
    result = assess(args.stage, audit, drawing, formats, ports, route, unrouted=unrouted)
    save(out/"summary.json", result)
    evidence = fingerprints({p.name: p for p in out.iterdir() if p.is_file()})
    save(out/"manifest.json", dict(entry=source.name, identity=dict(**identity,page=page),
                                   project=baseline, inputs=specs, evidence=evidence))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("schematic", "placement", "board"))
    for key in ("source", "expected", "rules", "brief", "ports", "blocks", "paths"):
        parser.add_argument("--"+key, type=Path, required=key in ("source","expected"))
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--out", type=Path)
    mode.add_argument("--compare", type=Path, help="check a previous run offline without refreshing it")
    parser.add_argument("--pcb")
    args = parser.parse_args()
    try:
        summary = compare(args) if args.compare else capture(args)
    except Exception as exc:
        print(json.dumps(dict(error=str(exc), status="invalid"), ensure_ascii=False))
        return 2
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return int(summary["status"] != "review")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
