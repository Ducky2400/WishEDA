"""Enumerate small local route variations and verify the best on independent copies."""

import argparse
from collections import Counter
from copy import deepcopy
import math
from pathlib import Path
import shutil
import sys

import local_route as route
from local_route import coord, inventory, read, require, save
from routing import Pad, point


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


def rank(board, seed, clearance):
    route.predict(board, seed)
    seen = set()
    rows = []
    for kind, plan in variants(seed):
        key = fingerprint(plan)
        if key in seen:
            continue
        seen.add(key)
        row = dict(id=len(rows) + 1, kind=kind, plan=plan)
        rows.append(row)
        try:
            predicted, patch = route.predict(board, plan)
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
    rows = rank(board, seed, args.clearance)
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
