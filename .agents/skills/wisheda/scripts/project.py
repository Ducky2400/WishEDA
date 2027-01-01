"""Offline board project review. No editor writes or production approval."""
import argparse
import json
from pathlib import Path

import board_limits
import verify
from placement import require
from review import distinct_keys, read_brief, review
from routing import number

GATES = ("requirements", "architecture", "parts", "assembly", "schematic",
         "placement", "routing", "delivery")


def read(path):
    return json.loads(path.read_text("utf-8-sig"), object_pairs_hook=distinct_keys)


def label(s):
    return isinstance(s, str) and bool(s.strip())


def parts(items, limits):
    require(isinstance(items, dict) and items, "declare critical parts")
    issues = []
    for ref, item in items.items():
        state = item["state"]
        require(label(ref) and state in ("candidate", "verified", "qualified", "placeholder", "rejected")
                and set(item) <= {"state", "model", "source", "pinout", "package", "basis", "limits"},
                f"invalid part {ref}")
        if state != "qualified":
            issues.append([ref, state])
        if state in ("verified", "qualified"):
            fields = ["model", "source", "pinout", "package"]
            for key in fields + (["basis"] if state == "qualified" else []):
                if not label(item.get(key)):
                    issues.append([ref, "missing", key])
        for key, interval in item.get("limits", {}).items():
            lo, hi = interval
            require(key in limits and number(lo) and number(hi) and lo <= hi, f"bad limit {key}")
            value = limits[key]
            if not number(value) or not lo <= value <= hi:
                issues.append([ref, "outside_rating", key, value, interval])
    return issues


def inspect(path, base=None, run=None):
    cfg = read(path)
    root = path.parent
    require({"revision", "parts", "reviews"} <= cfg.keys() <=
            {"revision", "parts", "reviews", "source", "pcb", "inputs", "limits", "concept"}, "check project fields")
    require(label(cfg["revision"]) and isinstance(cfg["reviews"], dict)
            and cfg["reviews"].keys() <= set(GATES), "check revision and review names")
    brief = read_brief(root/"brief.json")
    req = review(brief, read_brief(base) if base else None)
    gates = {name: [] for name in GATES}
    outstanding = {}
    if req["pending"] or req["conflicts"]:
        gates["requirements"].append(req)
    gates["parts"].extend(parts(cfg["parts"], brief["constraints"]))
    for name in GATES:
        note = cfg["reviews"].get(name)
        if not label(note) or not (root/note).is_file() or not (root/note).stat().st_size:
            gates[name].append("missing_review")
    if "concept" in cfg:
        gates["assembly"].extend(board_limits.assembly([], cfg["concept"]))
    limits = read(root/cfg["limits"]) if "limits" in cfg else None
    if "limits" in cfg:
        require(isinstance(limits, dict) and limits["pcb"] == cfg["pcb"], "limits PCB mismatch")
    if run is None:
        if limits:
            gates["placement"].append("limits_not_evaluated")
        gates["schematic"].append("missing_board_run")
    else:
        keys = {"expected", "rules", "blocks", "paths", "ports"}
        inputs = cfg["inputs"]
        require("expected" in inputs and inputs.keys() <= keys and label(cfg["pcb"]), "check board inputs")
        args = argparse.Namespace(stage="board", source=root/cfg["source"], pcb=cfg["pcb"],
                                  compare=run, brief=root/"brief.json" if "rules" in inputs else None,
                                  **{k: root/inputs[k] if k in inputs else None for k in keys})
        require(verify.input_paths(args).get("brief.json") == root/"brief.json", "bind brief and rules")
        checked = verify.compare(args)
        if checked["changed"]:
            gates["schematic"].append(checked)
        else:
            summary = read(run/"summary.json")
            outstanding = {k: summary[k] for k in ("review", "later", "formatBlockers", "stageBlockers")}
            if limits:
                require("geometry.json" in read(run/"manifest.json")["evidence"], "unbound geometry")
                result = board_limits.check(read(run/"geometry.json"), limits)
                for key in ("placement", "routing"):
                    gates[key].extend(result[key])
            for gate, keys in (("schematic", ("schematicStrict", "intentDifferences")),
                               ("routing", ("pcbStrict", "netlistDifferences", "ratlines"))):
                if summary[keys[0]] is not True or any(summary[k] != 0 for k in keys[1:]):
                    gates[gate].append("audit_failed")
            for issue in summary["missing"]:
                gate = "placement" if "inset" in issue else "schematic"
                gates["routing" if issue == "routing_coverage" else gate].append(issue)
            if checked["status"] != "review":
                gates["delivery"].append(checked["status"])
    blocked = {k: v for k, v in gates.items() if v}
    return dict(revision=cfg["revision"], status="blocked" if blocked else "review",
                next=next(iter(blocked), "engineering_review"), blockers=blocked,
                changed=req.get("changed", {}), outstanding=outstanding, productionApproved=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("--base", type=Path, help="previous brief.json")
    parser.add_argument("--run", type=Path, help="original verify.py board run")
    args = parser.parse_args()
    try:
        result = inspect(args.project, args.base, args.run)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError) as exc:
        print(json.dumps(dict(status="invalid", error=str(exc)), ensure_ascii=False))
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return int(bool(result["blockers"]))


if __name__ == "__main__":
    raise SystemExit(main())
