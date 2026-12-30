"""Trial a bounded single-net edit on a fresh offline copy, never the input."""

import argparse
from collections import Counter, defaultdict
from contextlib import contextmanager

import hashlib
import json
import math
from pathlib import Path
import shutil
import subprocess
import sys
import time

import check
import routing
from review import distinct_keys

ROOT = Path(__file__).parent


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=distinct_keys)


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")


def coord(p):
    routing.point(p)
    return tuple(round(x, 6) for x in p)


def terminals(lines, vias):
    """Require one connected patch with identical layer-specific leaf endpoints."""
    graph = defaultdict(list)
    centers = {coord(v["at"]) for v in vias}
    for line in lines:
        a, b = [(line["layer"], coord(line[k])) for k in ("a", "b")]
        require(a != b and b not in graph[a], "duplicate or zero-length edge")
        graph[a].append(b)
        graph[b].append(a)
    for center in centers:
        nodes = [key for key in graph if key[1] == center]
        require(len(nodes) >= 2, "include both sides of each moved via")
        for node in nodes[1:]:
            graph[nodes[0]].append(node)
            graph[node].append(nodes[0])
    seen, stack = set(), [next(iter(graph))]
    while stack:
        node = stack.pop()
        if node not in seen:
            seen.add(node)
            stack.extend(graph[node])
    require(len(seen) == len(graph), "disconnected patch")
    require(sum(map(len, graph.values())) == 2 * (len(graph) - 1), "loop in patch")
    return {node for node, ends in graph.items() if len(ends) == 1}


def predict(before, plan):
    require(set(plan) == {"pcb", "net", "box", "remove", "move", "paths"}, "invalid plan fields")
    net = plan["net"]
    require(isinstance(net, str) and net.strip() and plan["pcb"], "missing net or PCB")
    lo, hi = map(coord, plan["box"])

    def inside(p):
        require(all(l <= x <= h for l, x, h in zip(lo, coord(p), hi)), "outside edit box")

    remove, move = plan["remove"], plan["move"]
    require(
        isinstance(remove, list)
        and remove
        and len(remove) == len(set(remove))
        and isinstance(move, dict),
        "invalid selection",
    )
    old = [l for l in before["lines"] if l["id"] in remove]
    vias = [v for v in before["vias"] if v["id"] in move]
    require(len(old) == len(remove) and len(vias) == len(move), "stale selection")
    for obj in old + vias:
        require(obj["net"] == net and obj.get("locked") is False, "wrong net or locked selection")
    for l in old:
        inside(l["a"])
        inside(l["b"])
    for v in vias:
        require(v["type"] == 0, "unsupported via")
        inside(v["at"])
        inside(move[v["id"]])
    widths = {(l["layer"], l["width"]) for l in old}
    new = []
    for layer, width, points in plan["paths"]:
        require(
            type(layer) is int
            and layer in (1, 2)
            and routing.number(width)
            and (layer, width) in widths
            and len(points) >= 2,
            "check layer, width or path",
        )
        for p in points:
            inside(p)
        for a, b in zip(points, points[1:]):
            dx, dy = [abs(x - y) for x, y in zip(a, b)]
            require(min(dx, dy) == 0 or abs(dx - dy) < 1e-6, "use orthogonal or 45 degree segments")
            new.append(
                dict(
                    id=f"candidate-{len(new)}", net=net, layer=layer, width=width, a=a, b=b, locked=False
                )
            )
    require(new and {(l["layer"], l["width"]) for l in new} == widths, "layer or width change")
    require(len({coord(p) for p in move.values()}) == len(move), "coincident vias")
    moved = [dict(v, at=move[v["id"]]) for v in vias]
    require(terminals(old, vias) == terminals(new, moved), "changed patch terminals")
    predicted = dict(
        before,
        lines=[l for l in before["lines"] if l["id"] not in remove] + new,
        vias=[v for v in before["vias"] if v["id"] not in move] + moved,
    )
    return predicted, dict(old=old, vias=vias, move=move, new=new)


def compare(before, after, net):
    opts = argparse.Namespace(via_gap=8, short_widths=1, branch_diameters=1)

    def score(data):
        report = routing.review(data, opts)
        require(not report["skipped"], "incomplete routing coverage")
        lines = [l for l in data["lines"] if l["net"] == net]
        metrics = dict(
            byCode=report["byCode"],
            lines=len(lines),
            lengthMil=round(sum(math.dist(l["a"], l["b"]) for l in lines), 5),
        )
        # Primitive IDs may change when lines are recreated. Match by geometry and severity.
        keys = Counter(
            json.dumps({k: v for k, v in i.items() if k not in ("line", "lines")}, sort_keys=True)
            for i in report["issues"]
        )
        return metrics, keys

    a, left = score(before)
    b, right = score(after)
    removed = [json.loads(x) for x in (left - right).elements()]
    added = [json.loads(x) for x in (right - left).elements()]
    return dict(
        before=a,
        after=b,
        removed=removed,
        added=added,
        improved=bool(removed) and not added and b["lengthMil"] <= a["lengthMil"],
    )


def verify(expected, actual, patch):
    def signature(l):
        return (
            l["net"],
            l["layer"],
            l["width"],
            l["locked"],
            tuple(sorted([coord(l["a"]), coord(l["b"])])),
        )

    def stable(items):
        return Counter(json.dumps(o, sort_keys=True) for o in items)

    for key in ("pads", "silk"):
        require(stable(expected[key]) == stable(actual[key]), "unexpected change: " + key)

    def via_table(items):
        return {v["id"]: dict(v, at=coord(v["at"])) for v in items}

    require(
        len(expected["vias"]) == len(actual["vias"])
        and via_table(expected["vias"]) == via_table(actual["vias"]),
        "unexpected via change",
    )
    retained = {l["id"]: signature(l) for l in expected["lines"] if l not in patch["new"]}
    found = {l["id"]: signature(l) for l in actual["lines"] if l["id"] in retained}
    require(found == retained, "changed protected line")
    require(
        Counter(map(signature, expected["lines"])) == Counter(map(signature, actual["lines"])),
        "route readback differs from plan",
    )


def cli(*args):
    proc = subprocess.run(["lceda-pro", *args], capture_output=True, timeout=150)
    if proc.returncode:
        raise RuntimeError((proc.stderr or proc.stdout).decode("utf-8", "replace")[:500])
    reply = json.loads(proc.stdout)
    require(reply["ok"] is True, str(reply.get("error")))
    return reply["value"]


def invoke(session, script, params):
    return cli(
        "invoke",
        "--session",
        session,
        "--timeout",
        "120000",
        "--code-file",
        str(ROOT / script),
        "--args",
        json.dumps(params, separators=(",", ":")),
    )


@contextmanager
def opened(entry, pcb, *, page_only=False):
    info = cli("open", "--headless", "--mode", "offline", "--path", str(entry))
    session = info["sessionId"]
    require(
        info["headless"] is True and info["mode"] == "OFFLINE" and Path(info["path"]).samefile(entry),
        "session path or mode mismatch",
    )
    try:
        for _ in range(30):
            project = cli(
                "invoke",
                "--session",
                session,
                "--code",
                "return (await eda.dmt_Project.getCurrentProjectInfo())?.uuid ?? null",
            )
            if project:
                boards = cli(
                    "invoke",
                    "--session",
                    session,
                    "--code",
                    "return await eda.dmt_Board.getAllBoardsInfo()",
                )
                if boards:
                    require(len(boards) == 1, "expected a single board")
                    if not page_only:
                        require(pcb and boards[0]["pcb"]["uuid"] == pcb, "wrong board")
                    yield session, dict(project=project, pcb=pcb)
                    return
            time.sleep(0.5)
        raise RuntimeError("editor not ready")
    finally:
        cli("session", "close", "--session", session)


def inventory(folder):
    result = {}
    for path in folder.rglob("*"):
        require(
            not path.is_symlink() and not (getattr(path.lstat(), "st_file_attributes", 0) & 1024),
            "linked files not supported",
        )
        if path.is_file():
            result[str(path.relative_to(folder))] = hashlib.sha256(path.read_bytes()).hexdigest()
    return result


def inspect_board(entry, args, plan, phase):
    with opened(entry, plan["pcb"]) as (session, identity):
        code, audit = check.run(
            argparse.Namespace(
                stage="board",
                expected=args.expected,
                session=session,
                project=identity["project"],
                rules=args.rules,
                brief=args.brief,
            )
        )
        save(args.out / (phase + "-audit.json"), audit)
        r = audit["report"]
        require(code == 0 and r["checksPassed"] is True,
                f"{phase} board audit failed: {r['blockers']}")
        snapshot = invoke(session, "geometry.js", dict(**identity, routing=True))
        save(args.out / (phase + "-geometry.json"), snapshot)
        result = dict(
            project=identity["project"],
            edaPassed=r.get("edaChecksPassed", r["checksPassed"]),
            schematic=r["schematic"]["strict"],
            pcb=r["layout"]["strict"],
            ratlines=r["ratlines"],
            intent=len(r["intentDifferences"]),
            netlist=len(r["differences"]),
            design=audit.get("design"),
        )
        if phase == "before":
            predicted, patch = predict(snapshot, plan)
            delta = compare(snapshot, predicted, plan["net"])
            save(args.out / "preview.json", delta)
            require(delta["improved"], "no strict quality improvement")
            require(
                invoke(session, "apply-route.js", dict(**identity, patch=patch)) is True, "apply failed"
            )
        return snapshot, result


def inputs(args):
    source = args.source.resolve(strict=True)
    root = source.parent
    require(
        source.suffix.lower() == ".eprj3"
        and len(list(root.glob("*.eprj3"))) == 1
        and (root / "pcb").is_dir()
        and (root / "sch").is_dir(),
        "expected dedicated folder project",
    )
    out = args.out.resolve()
    require(not out.is_relative_to(root), "output must be outside project")
    require(bool(args.rules) == bool(args.brief), "supply rules and brief together")
    plan = read(args.plan)
    baseline = inventory(root)
    out.mkdir(parents=True, exist_ok=False)
    return source, out, plan, baseline


def trial(args):
    source, out, plan, baseline = inputs(args)
    root = source.parent
    save(out / "plan.json", plan)
    backup = out / "baseline"
    shutil.copytree(root, backup)
    require(inventory(backup) == baseline, "baseline mismatch")
    work = out / "trial"
    result = dict(status="failed", net=plan["net"])
    try:
        shutil.copytree(backup, work)
        require(inventory(work) == baseline, "copy mismatch")
        before, result["before"] = inspect_board(work / source.name, args, plan, "before")
        predicted, patch = predict(before, plan)
        after, result["after"] = inspect_board(work / source.name, args, plan, "after")
        require(result["before"]["project"] == result["after"]["project"], "project changed")
        result["comparison"] = compare(before, after, plan["net"])
        verify(predicted, after, patch)
        require(result["after"]["edaPassed"], "reopened electrical checks failed")
        require(result["before"]["design"] == result["after"]["design"], "design evidence changed")
        require(result["comparison"]["improved"], "reopened quality regressed")
        require(inventory(root) == baseline, "input changed")
        result["status"] = "improved"
    except Exception as exc:
        result["reason"] = str(exc)
        result["status"] = "rolled_back"
    chosen = work if result["status"] == "improved" else backup
    expected = inventory(chosen) if chosen == work else baseline
    pending = out / "pending"
    shutil.copytree(chosen, pending)
    require(inventory(pending) == expected, "output verification failed")
    pending.rename(out / "result")
    result["verified"] = True
    save(out / "comparison.json", result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("source", "plan", "expected", "out"):
        parser.add_argument("--" + key, type=Path, required=True)
    parser.add_argument("--rules", type=Path)
    parser.add_argument("--brief", type=Path)
    args = parser.parse_args()
    try:
        result = trial(args)
        print(
            json.dumps(
                {k: result[k] for k in ("status", "reason", "verified") if k in result},
                ensure_ascii=False,
            )
        )
        return int(result["status"] != "improved")
    except (ValueError, TypeError, OSError, KeyError, RuntimeError, subprocess.TimeoutExpired) as exc:
        print(json.dumps(dict(error=str(exc))))
        return 2


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
