"""Enumerate small local route variations and verify the best on independent copies."""

import argparse
from collections import Counter
from copy import deepcopy
from itertools import chain
import math
from pathlib import Path
import shutil
import sys

import board_limits
import local_route as route
from local_route import coord, inventory, read, require, save
from routing import Pad, point
from route_graph import trace_clear, Topology


def elbows(a, b):
    """Both shortest octilinear paths between two fixed points."""
    dx, dy = (y - x for x, y in zip(a, b))
    if not dx or not dy or abs(dx) == abs(dy):
        yield []
        return
    d = min(abs(dx), abs(dy))
    diagonal = [math.copysign(d, dx), math.copysign(d, dy)]
    for p, sign in [(a, 1), (b, -1)]:
        yield [list(coord([x + sign * v for x, v in zip(p, diagonal)]))]


def slide_bends(seed):
    """Split straight travel across both ends without lengthening the diagonal."""
    for k, (_, width, pts) in enumerate(seed["paths"]):
        for i, (a, b, c) in enumerate(zip(pts, pts[1:], pts[2:])):
            if any(p == b for _, _, path in seed["paths"] for p in (path[0], path[-1])):
                continue
            if b in seed["move"].values():
                continue
            dx, dy = (v - u for u, v in zip(a, c))
            run = abs(abs(dx) - abs(dy))
            if not dx or not dy or run < 2 * width:
                continue
            axis = int(abs(dy) > abs(dx))
            sign = math.copysign(1, (dx, dy)[axis])
            for first in (run - width, width, run / 2, run * 0.55, run * 0.45, run * 0.6, run * 0.4):
                left, right = list(a), list(c)
                left[axis] = round(left[axis] + sign * first, 6)
                right[axis] = round(right[axis] - sign * (run - first), 6)
                plan = deepcopy(seed)
                plan["paths"][k][2][i + 1 : i + 2] = [left, right]
                yield "split-run", plan


def chamfers(seed):
    """Cut one Manhattan corner without moving the chain ends or changing its layer."""
    (_, width, path), = seed["paths"]
    for i, (a, b, c) in enumerate(zip(path, path[1:], path[2:])):
        u, v = point(a)-point(b), point(c)-point(b)
        if not (u and v) or u.real*u.imag or v.real*v.imag or (u*v.conjugate()).real:
            continue
        for size in (min(abs(u), abs(v))/2, 2*width, width):
            if size < width or size >= min(abs(u), abs(v)):
                continue
            plan = deepcopy(seed)
            cut = [point(b)+d*size/abs(d) for d in (u, v)]
            plan["paths"][0][2][i+1:i+2] = [[z.real, z.imag] for z in cut]
            yield "chamfer", plan


def variants(seed):
    yield "seed", seed
    paths = seed["paths"]
    counts = Counter(coord(p) for _, _, pts in paths for p in pts)
    fixed = {coord(p) for p in seed["move"].values()}
    # Slide one via along an exit axis. Reconnect diagonal exits at their last bend.
    for vid, center in sorted(seed["move"].items()):
        step = min(w for _, w, pts in paths if center in pts)
        for axis in (0, 1):
            for scale in (-1, 1, -2, 2):
                dest = center.copy()
                dest[axis] = round(dest[axis] + scale * step, 6)
                plan = deepcopy(seed)
                plan["move"][vid] = dest
                for _, _, pts in plan["paths"]:
                    for i, p in enumerate(pts):
                        if p != center:
                            continue
                        pts[i] = dest
                        for j in (i - 1, i + 1):
                            if not 0 < j < len(pts) - 1:
                                continue
                            q = pts[j]
                            if counts[coord(q)] > 1 or coord(q) in fixed:
                                continue
                            if all(a != b for a, b in zip(q, center)):
                                q[axis] = round(q[axis] + scale * step, 6)
                yield "via-slide", plan
    for k, (_, _, pts) in enumerate(paths):
        for i in range(len(pts) - 2):
            for j in range(i + 2, len(pts)):
                middle = coord(pts[j - 1])
                if counts[middle] > 1 or middle in fixed:
                    break
                for bend in elbows(pts[i], pts[j]):
                    plan = deepcopy(seed)
                    plan["paths"][k][2][i + 1 : j] = bend
                    yield "shortcut" if not bend else "elbow", plan


def fingerprint(plan):
    return (
        tuple(sorted((k, coord(v)) for k, v in plan["move"].items())),
        tuple(
            sorted(
                (layer, width, *sorted((coord(a), coord(b))))
                for layer, width, pts in plan["paths"]
                for a, b in zip(pts, pts[1:])
            )
        ),
    )


def via_gap(board, plan):
    gaps = []
    for via in board["vias"]:
        if via["id"] not in plan["move"]:
            continue
        z = point(plan["move"][via["id"]])
        for line in board["lines"]:
            if line["net"] == plan["net"]:
                continue
            a = point(line["a"])
            d = point(line["b"]) - a
            t = max(0, min(1, ((z - a) / d).real)) if d else 0
            gaps.append(abs(z - a - t * d) - (via["diameter"] + line["width"]) / 2)
    return min(gaps, default=None)


def exit_offset(board, patch):
    """Worst normalized offset along a rectangular pad edge, zero at its midpoint."""
    worst = 0
    for raw in board["pads"]:
        if raw["net"] != patch["new"][0]["net"]:
            continue
        pad = Pad.read(raw)
        if not pad:
            continue
        for line in patch["new"]:
            if pad.layer not in (12, line["layer"]):
                continue
            a, b = point(line["a"]), point(line["b"])
            crossing = pad.corner(a, b) or pad.corner(b, a)
            if crossing:
                z = (crossing[0] - pad.center) / pad.axis
                worst = max(worst, min(abs(z.real) / pad.w, abs(z.imag) / pad.h))
    return round(worst, 6)


def rank(board, seed, clearance, automatic=False, chamfer=False, keepouts=None):
    _, original = route.predict(board, seed)
    if automatic:
        require(not seed["move"] and len(seed["paths"]) == 1, "expected single-layer automatic seed")
        graph = Topology(board, seed["net"], seed["paths"][0][0])
        for line in original["old"]:
            key = line["id"]
            require(not graph.blocked[key] and not graph.on_cycle(key), "protected original trace")
        for node, count in Counter(point(l[k]) for l in original["old"] for k in ("a", "b")).items():
            require(count == 1 or not graph.stops[node], "protected original junction")
    seen = set()
    rows = []
    for kind, plan in chain(variants(seed), slide_bends(seed) if automatic else (),
                            chamfers(seed) if automatic and chamfer else ()):
        key = fingerprint(plan)
        if key in seen:
            continue
        seen.add(key)
        row = dict(id=len(rows) + 1, kind=kind, plan=plan)
        rows.append(row)
        try:
            predicted, patch = route.predict(board, plan)
            if keepouts:
                require(not board_limits.exclusion(dict(lines=patch["new"], vias=[]), keepouts),
                        "route keepout")
            if automatic:
                require(trace_clear(board, patch, clearance), "trace clearance")
                graph = Topology(predicted, plan["net"], plan["paths"][0][0])
                require(not any(graph.blocked[l["id"]] for l in patch["new"]), "new implicit contact")
                require(
                    not any(graph.stops[point(z)] for z in plan["paths"][0][2][1:-1]),
                    "new protected junction",
                )
            gap = via_gap(board, plan)
            row["viaTraceGapMil"] = None if gap is None else round(gap, 5)
            require(gap is None or gap + 1e-6 >= clearance, "via to foreign trace clearance")
            delta = route.compare(board, predicted, plan["net"])
            row["preview"] = delta
            require(delta["improved"], "no strict improvement")
            travel = sum(math.dist(v["at"], plan["move"][v["id"]]) for v in patch["vias"])
            row["exitOffset"] = exit_offset(board, patch)
            row["score"] = [
                -len(delta["removed"]),
                delta["after"]["lengthMil"],
                delta["after"]["lines"],
                row["exitOffset"],
                -round(gap or 0, 5),
                round(travel, 5),
                row["id"],
            ]
        except ValueError as exc:
            row["rejected"] = str(exc)
        if len(rows) >= 32:
            break
    return sorted(rows, key=lambda r: r.get("score", [1]))


def run(args):
    require(math.isfinite(args.clearance) and args.clearance > 0, "positive clearance in mil required")
    require(1 <= args.limit <= 32, "limit must be 1..32")
    source, out, seed, manifest = route.inputs(args)
    backup = out / "baseline"
    shutil.copytree(source.parent, backup)
    require(inventory(backup) == manifest, "baseline mismatch")
    probe = out / "probe"
    shutil.copytree(backup, probe)
    with route.opened(probe / source.name, seed["pcb"]) as (session, identity):
        board = route.invoke(session, "geometry.js", dict(**identity, routing=True))
    save(out / "geometry.json", board)
    snapshot = getattr(args, "snapshot", None)
    keepouts = {}
    if snapshot:
        original = read(snapshot)
        discovery = snapshot.with_name("hotspots.json")
        if discovery.is_file():
            scan = read(discovery)
            keepouts = scan.get("keepouts", {})
            require(seed["net"] not in scan.get("protectedNets", []), "protected net")
            require(scan.get("selected") and scan["selected"]["plan"] == seed, "changed hotspot plan")
            require(args.clearance >= scan["clearanceMil"], "reduced hotspot clearance")
        require(original["pcb"] == board["pcb"] == seed["pcb"], "snapshot PCB mismatch")
        for field in ("lines", "vias", "pads", "silk"):
            require(
                sorted(original[field], key=str) == sorted(board[field], key=str),
                "stale snapshot: " + field,
            )
    rows = rank(board, seed, args.clearance, automatic=bool(snapshot), keepouts=keepouts)
    report = dict(clearanceMil=args.clearance, limit=args.limit, candidates=rows, selected=None)
    save(out / "ranking.json", report)
    winner = backup
    expected = manifest
    attempts = 0
    for row in rows:
        if "score" not in row or attempts >= args.limit:
            break
        attempts += 1
        folder = out / f"candidate-{row['id']}"
        path = out / f"plan-{row['id']}.json"
        save(path, row["plan"])
        trial_args = argparse.Namespace(**vars(args))
        trial_args.source = backup / source.name
        trial_args.plan = path
        trial_args.out = folder
        result = route.trial(trial_args)
        require(result["verified"] and inventory(backup) == manifest, "trial integrity failure")
        row["status"] = result["status"]
        row["reason"] = result.get("reason")
        if result["status"] == "improved":
            if result["comparison"] != row["preview"]:
                row["status"] = "preview_mismatch"
            elif report["selected"] is None:
                report["selected"] = row["id"]
                winner = folder / "result"
                expected = inventory(winner)
        save(out / "ranking.json", report)
    require(inventory(source.parent) == manifest and inventory(backup) == manifest, "input changed")
    pending = out / "pending"
    shutil.copytree(winner, pending)
    require(inventory(pending) == expected, "output mismatch")
    pending.rename(out / "result")
    report.update(
        status="improved" if winner != backup else "rolled_back", verified=True, attempts=attempts
    )
    save(out / "ranking.json", report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("source", "plan", "expected", "out", "rules", "brief"):
        parser.add_argument("--" + key, type=Path, required=key not in ("rules", "brief"))
    parser.add_argument(
        "--clearance", type=float, required=True, help="minimum via to foreign trace gap in mil"
    )
    parser.add_argument("--snapshot", type=Path, help="bind an automatic hotspot plan to its geometry")
    parser.add_argument("--limit", type=int, default=2, help="maximum editor trials")
    try:
        report = run(parser.parse_args())
        print(report["status"], report["selected"], "attempts", report["attempts"])
        return int(report["selected"] is None)
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
