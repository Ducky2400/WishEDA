"""Read-only discovery of bounded, two-terminal routing tasks from a board snapshot."""

import argparse
from collections import Counter
import math
from pathlib import Path
import sys

import board_limits
import local_route as route
import route_choices
from routing import point, review
from route_graph import Topology


def bounds(points):
    return [[fn(axis) for axis in zip(*points)] for fn in (min, max)]


def clusters(issues, radius):
    """Single-link spatial components. Only shared vias bridge unlike layers."""
    remaining = set(range(len(issues)))
    while remaining:
        stack = [min(remaining)]
        remaining.remove(stack[0])
        group = []
        while stack:
            i = stack.pop()
            a = issues[i]
            group.append(a)
            for j in sorted(remaining):
                b = issues[j]
                if a["net"] != b["net"]:
                    continue
                shared = a.get("via") and a["via"] == b.get("via")
                if shared or (a["layer"] == b["layer"] and math.dist(a["at"], b["at"]) <= radius):
                    remaining.remove(j)
                    stack.append(j)
        yield group


def discover(board, pcb, radius, protected):
    route.require(pcb and board.get("pcb") == pcb, "wrong PCB")
    route.require(math.isfinite(radius) and radius > 0, "positive radius required")
    audit = review(board, argparse.Namespace(via_gap=8, short_widths=1, branch_diameters=1))
    lines = {l["id"]: l for l in board["lines"]}
    route.require(len(lines) == len(board["lines"]), "duplicate line ID")
    regions = []
    graphs = {}
    for group in clusters(audit["issues"], radius):
        net = group[0]["net"]
        region = dict(net=net, box=bounds([a["at"] for a in group]), issues=group, chains=[])
        regions.append(region)
        if audit["skipped"] or not net or net in protected:
            region["blocked"] = "incomplete coverage" if audit["skipped"] else "protected net"
            continue
        seen = set()
        for issue in group:
            if issue["code"] in {"trace_overlap","trace_cycle"}:
                continue
            keys = set(issue.get("lines", []))
            if "line" in issue:
                keys.add(issue["line"])
            for key in sorted(keys):
                layer = lines[key]["layer"]
                if layer not in (1, 2) or key in seen:
                    continue
                if (net, layer) not in graphs:
                    graphs[net, layer] = Topology(board, net, layer)
                graph = graphs[net, layer]
                chain = graph.chain(key, point(issue["at"]), radius)
                chain["layer"] = layer
                region["chains"].append(chain)
                seen.update(chain.get("lines", [key]))
        if not region["chains"]:
            region["blocked"] = "no trace anchor"
    regions.sort(
        key=lambda r: (-len(r["issues"]), -len({a["code"] for a in r["issues"]}), r["net"], r["box"])
    )
    return dict(
        radiusMil=radius,
        protectedNets=sorted(protected),
        pcb=pcb,
        coverage=audit["coverage"],
        skipped=audit["skipped"],
        regions=regions,
    )


def select(board, report, clearance, limit, chamfer=False):
    """Try high-density regions first. Supply only a preview-passing seed."""
    route.require(
        math.isfinite(clearance) and clearance > 0 and limit > 0, "invalid clearance or budget"
    )
    report.update(
        selected=None,
        attempts=0,
        limit=limit,
        clearanceMil=clearance,
        stopReason="incomplete_coverage" if report["skipped"] else "no_eligible_chain",
    )
    visited = set()
    for i, region in enumerate(report["regions"]):
        for j, chain in enumerate(region["chains"]):
            if "blocked" in chain:
                continue
            ids = chain["lines"]
            if len(ids) < 2:
                chain["blocked"] = ["single segment"]
                continue
            key = frozenset(ids)
            if key in visited:
                continue
            if report["attempts"] >= limit:
                report["stopReason"] = "budget_exhausted"
                return
            visited.add(key)
            report["attempts"] += 1
            report["stopReason"] = "no_improvement"
            pts = [n["at"] for n in chain["nodes"]]
            plan = dict(
                pcb=report["pcb"],
                net=region["net"],
                box=bounds(pts),
                remove=ids,
                move={},
                paths=[[chain["layer"], chain["width"], pts]],
            )
            try:
                rows = route_choices.rank(board, plan, clearance, automatic=True, chamfer=chamfer,
                                          keepouts=report.get("keepouts"))
            except ValueError as exc:
                chain["blocked"] = [str(exc)]
                continue
            chain["rejections"] = Counter(r["rejected"] for r in rows if "rejected" in r)
            if "score" not in rows[0]:
                chain["blocked"] = ["no improving variant"]
                continue
            report["stopReason"] = "selected"
            best = rows[0]
            report["selected"] = dict(region=i, chain=j, plan=best["plan"], preview=best["preview"])
            return


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path)
    parser.add_argument("--session")
    parser.add_argument("--project")
    parser.add_argument("--pcb", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--radius", type=float, default=100)
    parser.add_argument("--protect-net", action="append", default=[])
    parser.add_argument("--limits", type=Path, help="protect every declared critical net")
    parser.add_argument("--chamfer", action="store_true", help="also try local 45 degree cuts")
    parser.add_argument("--limit", type=int, default=6)
    parser.add_argument("--clearance", type=float, required=True)
    args = parser.parse_args()
    try:
        if args.snapshot:
            route.require(not args.session and not args.project, "choose snapshot or session")
            board = route.read(args.snapshot)
        else:
            route.require(args.session and args.project, "missing session/project")
            board = route.invoke(
                args.session, "geometry.js", dict(project=args.project, pcb=args.pcb, routing=True)
            )
        protected = set(args.protect_net)
        if args.limits:
            rules = route.read(args.limits)
            board_limits.check(board, rules)
            for spec in rules.get("classes", {}).values():
                protected.update(spec["nets"])
        report = discover(board, args.pcb, args.radius, protected)
        if args.limits:
            report["keepouts"] = rules.get("keepouts", {})
        select(board, report, args.clearance, args.limit, args.chamfer)
        args.out.mkdir(parents=True, exist_ok=False)
        route.save(args.out / "geometry.json", board)
        route.save(args.out / "hotspots.json", report)
        if report["selected"]:
            route.save(args.out / "plan.json", report["selected"]["plan"])
        print(
            len(report["regions"]),
            "regions",
            report["attempts"],
            "chains",
            bool(report["selected"]),
            "selected",
        )
        return int(not report["selected"])
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
