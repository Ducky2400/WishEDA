"""Read-only envelope and critical-net checks, in mil. Not an impedance solver."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
from itertools import combinations
import math

from placement import require
from review import distinct_keys
from route_graph import nearest, segment_gap
from routing import number, point


def assembly(pads, volumes):
    """Fixed boxes or offsets from a unique pad, including plug travel and keepouts."""
    anchors = defaultdict(list)
    for pad in pads:
        anchors[pad["ref"], pad["pin"]].append(point(pad["at"]))
    boxes = {}
    require(isinstance(volumes, dict) and volumes, "empty assembly")
    for name, spec in volumes.items():
        require(name.strip() and set(spec) <= {"box", "anchor"}, "check volume")
        box = spec["box"]
        require(isinstance(box, list) and len(box) == 6 and all(map(number, box))
                and all(a < b for a, b in zip(box, box[3:])), f"bad box: {name}")
        origin = 0j
        if "anchor" in spec:
            key = spec["anchor"]
            require(isinstance(key, list) and len(anchors[tuple(key)]) == 1, f"ambiguous anchor {name}")
            origin = anchors[tuple(key)][0]
        boxes[name] = [v+d for v, d in zip(box, [origin.real, origin.imag, 0]*2)]
    return [["collision", a, b] for (a, x), (b, y) in combinations(boxes.items(), 2)
            if all(max(x[i], y[i]) < min(x[i+3], y[i+3])-1e-6 for i in range(3))]


def traces(board, classes):
    require(isinstance(classes, dict) and classes, "empty net classes")
    nets = {p["net"] for p in board["pads"] if p["net"]}
    metrics, issues, seen = {}, [], set()
    for group, spec in classes.items():
        require(group.strip() and set(spec) <= {"nets", "minWidth", "maxLength", "maxVias", "maxSkew"}
                and len(spec) > 1, "check class fields")
        names = spec["nets"]
        require(isinstance(names, list) and names and len(set(names)) == len(names)
                and set(names) <= nets and not seen.intersection(names), f"check nets in {group}")
        seen.update(names)
        for key in spec.keys() - {"nets"}:
            value = spec[key]
            require(number(value) and value >= 0 and (key != "maxVias" or type(value) is int)
                    and (key != "minWidth" or value > 0), f"bad limit {group}.{key}")
        for n in names:
            lines = [l for l in board["lines"] if l["net"] == n]
            if not lines:
                issues.append([group, n, "no_traces"])
                continue
            require(all(number(l["width"]) and l["width"] > 0 for l in lines), "bad trace width")
            length = math.fsum(abs(point(l["a"])-point(l["b"])) for l in lines)
            stats = dict(minWidth=min(l["width"] for l in lines), maxLength=length,
                         maxVias=sum(v["net"] == n for v in board["vias"]))
            metrics[n] = dict(width=stats["minWidth"], length=length, vias=stats["maxVias"])
            for key, actual in stats.items():
                if key in spec and (actual < spec[key] if key == "minWidth" else actual > spec[key]):
                    issues.append([group, n, key, actual, spec[key]])
        if "maxSkew" in spec:
            require(len(names) == 2, "skew requires two nets")
            if all(n in metrics for n in names):
                delta = abs(metrics[names[0]]["length"] - metrics[names[1]]["length"])
                if delta > spec["maxSkew"]:
                    issues.append([group, "maxSkew", delta, spec["maxSkew"]])
    return metrics, issues


def rect(coords):
    x, y, u, v = coords
    require(all(map(number, coords)) and x < u and y < v, "invalid rectangle")
    return [complex(x, y), complex(u, v)]


def crosses(a, b, box):
    """Clip a closed segment to the two axis intervals of an envelope."""
    start, end = 0, 1
    for axis in ("real", "imag"):
        x, dx = getattr(a, axis), getattr(b-a, axis)
        low, high = (getattr(p, axis) for p in box)
        if not dx:
            if not low <= x <= high:
                return False
        else:
            t, u = sorted(((low-x)/dx, (high-x)/dx))
            start, end = max(start, t), min(end, u)
    return start <= end


def exclusion(board, areas):
    """All-layer projection with round caps, including boundary contact."""
    require(isinstance(areas, dict), "invalid keepouts")
    issues = []
    for name, box in areas.items():
        lo, hi = rect(box)
        corners = (lo, complex(lo.real, hi.imag), hi, complex(hi.real, lo.imag), lo)
        edges = list(zip(corners, corners[1:]))
        for kind in ("lines", "vias"):
            for item in board[kind]:
                size = item["width" if kind == "lines" else "diameter"]
                require(number(size) and size > 0, "invalid copper size")
                a, b = (item["a"], item["b"]) if kind == "lines" else (item["at"],)*2
                a, b = point(a), point(b)
                if crosses(a, b, [lo, hi]) or any(
                    (abs(a-nearest(a,c,d)) if a == b else segment_gap(a,b,c,d)) <= size/2 + 1e-6
                    for c,d in edges
                ):
                    issues.append(["keepout", name, item["net"], item["id"]])
    return issues


def check(board, rules):
    require(board["unit"] == "mil" and rules["pcb"] == board["pcb"] and rules["pcb"]
            and {"pcb"} < rules.keys() <= {"pcb", "volumes", "classes", "keepouts"}, "check limits scope")
    collisions = assembly(board["pads"], rules["volumes"]) if "volumes" in rules else []
    metrics, issues = traces(board, rules["classes"]) if "classes" in rules else ({}, [])
    issues.extend(exclusion(board, rules.get("keepouts", {})))
    return dict(placement=collisions, routing=issues, metrics=metrics)


def changes(before, after):
    """Ignore regenerated IDs and list order, retain duplicate geometry."""
    def groups(board):
        result = defaultdict(list)
        for kind in ("pads", "lines", "vias"):
            for item in board[kind]:
                shape = {k:v for k,v in item.items() if k != "id"}
                result[item["net"]].append((kind, json.dumps(shape, sort_keys=True)))
        return {k:sorted(v) for k,v in result.items()}
    require(before["pcb"] == after["pcb"] and before["unit"] == after["unit"], "snapshot mismatch")
    a, b = groups(before), groups(after)
    return sorted(k for k in a.keys() | b.keys() if a.get(k) != b.get(k))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("limits", type=Path)
    parser.add_argument("--previous", type=Path)
    args = parser.parse_args()
    try:
        def load(path):
            return json.loads(path.read_text("utf-8-sig"), object_pairs_hook=distinct_keys)
        snapshot = load(args.snapshot)
        result = check(snapshot, load(args.limits))
        if args.previous:
            result["changedNets"] = changes(load(args.previous), snapshot)
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
        raise SystemExit(int(bool(result["placement"] or result["routing"])))
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError) as exc:
        parser.error(str(exc))
