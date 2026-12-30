"""Compare offline top-view placements. Never write to EDA or authorize routing."""
import argparse
from collections import defaultdict
from html import escape
from itertools import combinations
import json
from pathlib import Path

from placement import inspect, require
from review import distinct_keys
from routing import Pad, number, point, xy


def rect(coords):
    x, y, u, v = coords
    require(all(map(number, coords)) and x < u and y < v, "invalid rectangle")
    return [complex(x, y), complex(u, v)]


def bounds(points):
    xs = [z.real for z in points]
    ys = [z.imag for z in points]
    return [complex(min(xs), min(ys)), complex(max(xs), max(ys))]


def conflict(a, b, gap):
    return all(max(f(a[0]), f(b[0])) < min(f(a[1]), f(b[1])) + gap
               for f in (lambda z: z.real, lambda z: z.imag))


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


def evaluate(snapshot, plan, moves, transforms=None):
    board = rect(plan["board"])
    gap = plan["gap"]
    require(number(gap) and gap >= 0, "invalid gap")
    parts = defaultdict(list)
    for p in snapshot["pads"]:
        require(isinstance(p["ref"], str) and p["ref"], "missing designator")
        parts[p["ref"]].append(p)
    require(parts and isinstance(plan["movable"], list) and set(plan["movable"]) <= parts.keys()
            and isinstance(moves, dict) and moves.keys() <= set(plan["movable"]), "unknown or fixed part")
    bodies = plan.get("bodies", {})
    require(bodies.keys() <= parts.keys(), "unknown body")
    boxes, pads, issues, pending = {}, [], [], []
    pins, nets = defaultdict(list), defaultdict(list)
    for ref, group in parts.items():
        corners = []
        for p in group:
            pad = Pad.read(p)
            require(pad is not None, f"unsupported pad: {ref}")
            corners.extend(pad.center + pad.axis * complex(x, y)
                           for x in (-pad.w, pad.w) for y in (-pad.h, pad.h))
        pivot = sum(bounds(corners)) / 2
        dx, dy, angle = moves.get(ref, [0, 0, 0])
        require(number(angle) and angle in (0, 90, 180, 270), "expected quarter turns")
        turn = (1, 1j, -1, -1j)[int(angle / 90)]
        offset = point([dx, dy]) + pivot * (1 - turn)
        if transforms is not None and ref in moves:
            transforms[ref] = [offset.real, offset.imag, angle]
        if ref in bodies:
            corners.extend(rect(bodies[ref]))
        lo, hi = boxes[ref] = bounds([z * turn + offset for z in corners])
        if lo.real < board[0].real or lo.imag < board[0].imag or hi.real > board[1].real or hi.imag > board[1].imag:
            issues.append(["outside", ref])
        for i, area in enumerate(plan.get("keepouts", [])):
            if conflict(boxes[ref], rect(area), gap):
                issues.append(["keepout", ref, i])
        for p in group:
            at = point(p["at"]) * turn + offset
            pins[ref, p["pin"]].append((at, p["net"]))
            if p["net"]:
                nets[p["net"]].append(at)
            pads.append(dict(ref=ref, pin=p["pin"], at=[at.real, at.imag]))
    for a, b in combinations(boxes, 2):
        if conflict(boxes[a], boxes[b], gap):
            issues.append(["spacing", a, b])
    ports = []
    if plan["ports"]:
        ports = inspect(dict(snapshot, pads=pads), dict(pcb=plan["pcb"], ports=plan["ports"]))["ports"]
        for p in ports:
            for problem in p["problems"]:
                (pending if problem == "inset_unverified" else issues).append([problem, p["ref"]])
    links, score = [], 0
    for a, b, weight, *limits in plan["links"]:
        require(len(limits) <= 1 and all(number(n) and n > 0 for n in limits),
                "expected optional positive distance limit in mil")
        require(all(isinstance(pin,list) and len(pin) == 2 and all(isinstance(s,str) and s for s in pin)
                    for pin in (a,b)), "expected [ref, pin]")
        require(number(weight) and weight > 0 and a != b, "bad link")
        (u, net), = pins[tuple(a)]
        (v, other), = pins[tuple(b)]
        require(net and net == other, f"check link {a} to {b}")
        if limits and abs(u-v) > limits[0] + 1e-6:
            issues.append(["link_too_long", a, b, abs(u-v), limits[0]])
        score += weight * abs(u - v)
        obstacles = [ref for ref,box in boxes.items()
                     if ref not in (a[0],b[0]) and crosses(u,v,box)]
        links.append(dict(net=net, pins=[a,b], distance=abs(u-v), ends=[xy(u),xy(v)],
                          obstacles=obstacles))
    hpwl = sum(abs(b.real-a.real) + abs(b.imag-a.imag) for a,b in map(bounds, nets.values()))
    return dict(issues=issues, pending=pending, ports=ports, links=links, weighted=score, hpwl=hpwl,
                obstructed=sum(bool(link["obstacles"]) for link in links),
                boxes={r:list(map(xy, box)) for r,box in boxes.items()})


def compare(snapshot, plan):
    require(snapshot["unit"] == "mil" and isinstance(snapshot["pcb"],str)
            and snapshot["pcb"].strip() and snapshot["pcb"] == plan["pcb"],
            "check PCB UUID and unit")
    require(set(plan) <= {"pcb","board","movable","gap","bodies","keepouts","ports","links","cases"}
            and isinstance(plan["ports"], list) and plan["links"] and isinstance(plan["cases"], dict)
            and len(plan["cases"]) >= 2, "check plan fields, links and cases")
    require(all(name.strip() for name in plan["cases"]), "empty case name")
    results = {name:evaluate(snapshot, plan, moves) for name,moves in plan["cases"].items()}
    def score(name):
        return results[name]["obstructed"], results[name]["weighted"], results[name]["hpwl"]
    ranked = sorted((name for name,r in results.items() if not r["issues"]), key=score)
    def dominates(a,b):
        return score(a) != score(b) and all(x <= y for x,y in zip(score(a),score(b)))
    best = [n for n in ranked if not any(dominates(m,n) for m in ranked)]
    return dict(unit="mil", cases=results, ranked=ranked, shortlist=best, visualReviewRequired=True)


def preview(plan, results):
    x,y,u,v = plan["board"]
    size = min(u-x,v-y) / 65
    html = ['<meta charset="utf-8"><title>Placement</title><style>body{font:16px sans-serif}'
            'section{display:inline-block;vertical-align:top;width:480px;max-width:100%}'
            'svg{background:#eef5f6;width:98%}</style><h2>布局草图 · 顶视 · mil</h2>'
            '<p>蓝色为允许移动件，灰色为固定件，红色为冲突或禁布区。橙线为关键连接，紫线穿过其他器件框。仅供目检。</p>']
    for name,r in results["cases"].items():
        status = "淘汰" if r["issues"] else "入围" if name in results["shortlist"] else "备选"
        html.append(f'<section><h3>{escape(name)} · {status}</h3>'
                    f'<p>穿框 {r["obstructed"]}　加权距离 {r["weighted"]:.1f}　HPWL {r["hpwl"]:.1f}</p>'
                    f'<p>{escape(str(r["issues"] + r["pending"]))}</p>'
                    f'<svg viewBox="{x} {-v} {u-x} {v-y}" font-size="{size}">')
        for a,b,c,d in plan.get("keepouts", []):
            html.append(f'<rect x="{a}" y="{-d}" width="{c-a}" height="{d-b}" fill="#fbb"/>')
        for ref,((a,b),(c,d)) in r["boxes"].items():
            color = "#b5dafa" if ref in plan["movable"] else "#ccd6db"
            if any(ref in i[1:] for i in r["issues"]):
                color = "#fa9999"
            html.append(f'<rect x="{a}" y="{-d}" width="{c-a}" height="{d-b}" fill="{color}" stroke="#355"/>'
                        f'<text x="{(a+c)/2}" y="{-(b+d)/2+size/3}" text-anchor="middle">{escape(ref)}</text>')
        for link in r["links"]:
            (a,b),(c,d) = link["ends"]
            color = "#9527a2" if link["obstacles"] else "#df6900"
            html.append(f'<path d="M{a} {-b}L{c} {-d}" stroke="{color}" stroke-width="{size/6}"/>')
        html.append('</svg></section>')
    return ''.join(html)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("snapshot", "plan", "html"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    try:
        snapshot, plan = (json.loads(p.read_text(encoding="utf-8-sig"), object_pairs_hook=distinct_keys)
                          for p in (args.snapshot, args.plan))
        result = compare(snapshot, plan)
        output = json.dumps(result, allow_nan=False)
        with args.html.open("x", encoding="utf-8") as f:
            f.write(preview(plan,result))
        print(output)
        raise SystemExit(0 if result["ranked"] else 1)
    except (OSError, KeyError, TypeError, AttributeError, ValueError, IndexError, OverflowError) as exc:
        parser.error(str(exc))
