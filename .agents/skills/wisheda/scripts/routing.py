"""Advisory PCB quality checks. No layout edits, no DRC sign-off."""

import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass
from itertools import combinations
import json
import math
from pathlib import Path
import subprocess
import sys

EPS = 1e-6
HINTS = {
    "trace_stub": "分支末端未落在已知焊盘或孔上。查残留短线、铺铜连接、测试支线与天线设计。",
    "trace_overlap": "同层同网中心线重合。核对重复图元和变宽意图，不直接删线。",
    "trace_cycle": "所示边闭合了同网回路。核实并联、屏蔽、回流或旧线残留，不自动断环。",
    "drill_pad": "钻孔投影进入焊盘。先确认塞孔、填孔及装配工艺，再决定是否外移。",
    "via_pad": "核对铜环与焊盘的边距、网名和扇出余量，另查板厂规则。",
    "branch_near_via": "对照分支夹角和过孔位置。评估合并至孔中心或移开分支，避免短折返。",
    "pad_corner": "核对矩形焊盘出线，若空间允许从边中部引出。",
    "short_segment": "查看两端相邻线段。合并前确认分支、线宽变化及长度约束。",
    "acute": "检查同层锐角和交叉点，评估移动节点或调整接入方向。",
    "right_angle": "核对是否刻意保留直角，必要时用两段 45 度转角。",
    "close_via_pair": "核对换层目的和回流路径，不能仅凭距离删孔。",
    "silk_hole_box": "在丝印、阻焊和钻孔输出上复核文字是否跨孔。",
    "silk_pad_box": "对照实际字形与阻焊开窗，边界框可能包含留白。",
}


def number(x):
    return type(x) in (int, float) and math.isfinite(x)


def point(xy):
    if len(xy) != 2 or not all(map(number, xy)):
        raise ValueError("invalid coordinate")
    return complex(*xy)


def xy(p):
    return [round(p.real, 6), round(p.imag, 6)]


def box_distance(z, w, h):
    x, y = abs(z.real) - w, abs(z.imag) - h
    return math.hypot(max(0, x), max(0, y)) + min(0, max(x, y))


@dataclass
class Pad:
    ref: str
    net: str
    layer: int
    center: complex
    axis: complex
    w: float
    h: float
    radius: float
    polygon: tuple = ()

    @classmethod
    def read(cls, p):
        shape = p["shape"]
        if p["special"] or not shape:
            return None
        if shape[0] == "POLYGON":
            # In component-pad readback the explicit polygon is already in board coordinates.
            data = shape[1]
            if len(data) < 9 or data[2] != "L":
                return None
            coords = data[:2] + data[3:]
            if len(coords) % 2 or not all(map(number, coords)):
                return None
            vertices = tuple(complex(x, y) for x, y in zip(coords[::2], coords[1::2]))
            if vertices[0] != vertices[-1] or len(set(vertices)) < 3:
                return None
            xs, ys = coords[::2], coords[1::2]
            w, h = (max(xs) - min(xs)) / 2, (max(ys) - min(ys)) / 2
            center = complex(min(xs) + w, min(ys) + h)
            return cls(f'{p["ref"]}.{p["pin"]}', p["net"], p["layer"], center, 1 + 0j, w, h, 0, vertices)
        if shape[0] not in ("RECT", "OVAL", "ELLIPSE"):
            return None
        kind, width, height, *rest = shape
        if not all(map(number, [width, height, p["rotation"]])) or min(width, height) <= 0:
            raise ValueError("invalid pad dimensions")
        if (kind == "RECT" and any(rest)) or (kind == "ELLIPSE" and width != height):
            return None
        angle = math.radians(p["rotation"])
        radius = 0 if kind == "RECT" else min(width, height) / 2
        return cls(
            f'{p["ref"]}.{p["pin"]}',
            p["net"],
            p["layer"],
            point(p["at"]),
            complex(math.cos(angle), math.sin(angle)),
            width / 2,
            height / 2,
            radius,
        )

    def distance(self, z):
        if self.polygon:
            inside, gap = False, math.inf
            for a, b in zip(self.polygon, self.polygon[1:]):
                if a == b:
                    continue
                t = max(0, min(1, ((z - a) / (b - a)).real))
                gap = min(gap, abs(z - (a + t * (b - a))))
                if (a.imag > z.imag) != (b.imag > z.imag):
                    x = a.real + (z.imag - a.imag) * (b.real - a.real) / (b.imag - a.imag)
                    if z.real < x:
                        inside = not inside
            return -gap if inside else gap
        local = (z - self.center) / self.axis
        return box_distance(local, self.w - self.radius, self.h - self.radius) - self.radius

    def corner(self, a, b):
        # Follow the centerline from inside the rectangle to the first edge.
        if self.polygon or self.radius or self.distance(a) > EPS or self.distance(b) <= EPS:
            return None
        z, v = (a - self.center) / self.axis, (b - a) / self.axis
        t = min(
            (math.copysign(limit, d) - s) / d
            for s, d, limit in [(z.real, v.real, self.w), (z.imag, v.imag, self.h)]
            if d != 0
        )
        hit = z + t * v
        return a + t * (b - a), math.hypot(self.w - abs(hit.real), self.h - abs(hit.imag))


def copper_checks(pads, vias, silk, margin, add, skipped):
    for v in vias:
        pos, radius = point(v["at"]), v["diameter"] / 2
        for p in pads:
            distance = p.distance(pos)
            edge = distance - radius
            if edge < margin - EPS or edge <= 0:
                add(
                    "drill_pad" if distance < v["hole"] / 2 else "via_pad",
                    v["net"],
                    pos,
                    via=v["id"],
                    pad=p.ref,
                    padNet=p.net,
                    layer=p.layer,
                    edgeMil=round(edge, 4),
                    holeGapMil=round(distance - v["hole"] / 2, 4),
                )
    for t in silk:
        b = t["box"]
        if not b or not all(number(b.get(k)) for k in ("minX", "maxX", "minY", "maxY")):
            skipped["textBox"] += 1
            continue
        w, h = (b["maxX"] - b["minX"]) / 2, (b["maxY"] - b["minY"]) / 2
        if min(w, h) <= 0:
            skipped["textBox"] += 1
            continue
        pos = complex(b["minX"] + w, b["minY"] + h)
        for v in vias:
            if box_distance(point(v["at"]) - pos, w, h) < v["hole"] / 2:
                add(
                    "silk_hole_box",
                    v["net"],
                    point(v["at"]),
                    text=t["text"],
                    via=v["id"],
                    layer=t["layer"],
                )
        for p in pads:
            if p.layer not in (12, t["layer"] - 2):
                continue
            # Conservative bounding boxes, not rendered glyph outlines.
            c, s = abs(p.axis.real), abs(p.axis.imag)
            if box_distance(p.center - pos, w + c * p.w + s * p.h, h + s * p.w + c * p.h) < -EPS:
                add("silk_pad_box", p.net, p.center, text=t["text"], pad=p.ref, layer=t["layer"])


def check_redundancy(groups, vias, add):
    """Split at explicit contacts. Report parallel coverage and independent cycles separately."""
    parents = {}

    def root(node):
        parents.setdefault(node, node)
        while parents[node] != node:
            parents[node] = parents[parents[node]]
            node = parents[node]
        return node

    def join(a, b):
        a, b = root(a), root(b)
        parents[a] = b
        return a != b

    centers = defaultdict(set)
    for via in vias:
        net = via["net"]
        z = point(via["at"])
        centers[net].add(z)
        join((net, 1, z), (net, 2, z))
    for (net, layer), lines in sorted(groups.items()):
        nodes = {z for a, b, _ in lines for z in (a, b)} | centers[net]
        edges = defaultdict(list)
        for a, b, line in lines:
            cuts = []
            for z in nodes:
                t = (z - a) / (b - a)
                if abs(t.imag) * abs(b - a) <= EPS and 0 <= t.real <= 1:
                    cuts.append((t.real, z))
            cuts.sort(key=lambda item: item[0])
            for (_, u), (_, v) in zip(cuts, cuts[1:]):
                edge = tuple(sorted((u, v), key=lambda p: (p.real, p.imag)))
                edges[edge].append(line["id"])
        for (a, b), ids in sorted(edges.items(), key=lambda item: tuple(xy(z) for z in item[0])):
            if len(ids) > 1:
                add("trace_overlap", net, a, layer=layer, end=xy(b), lines=sorted(ids), copies=len(ids))
            if not join((net, layer, a), (net, layer, b)):
                add("trace_cycle", net, a, layer=layer, end=xy(b), lines=ids)


def check_group(net, layer, lines, pads, vias, options, add, counts):
    # Split a trunk at endpoints of other segments on the same net and layer.
    nodes = {z: [] for a, b, _ in lines for z in (a, b)}
    nodes.update({point(v["at"]): [] for v in vias})
    for a, b, line in lines:
        delta = b - a
        for z, rays in nodes.items():
            t = (z - a) / delta
            if abs(t.imag) * abs(delta) > EPS or not 0 <= t.real <= 1:
                continue
            for end in (a, b):
                if abs(end - z) > EPS:
                    rays.append(((end - z) / abs(end - z), line["id"]))
        for p in pads:
            hit = p.corner(a, b) or p.corner(b, a)
            if hit and hit[1] <= line["width"] / 2:
                add(
                    "pad_corner",
                    net,
                    hit[0],
                    layer=layer,
                    pad=p.ref,
                    line=line["id"],
                    cornerMil=round(hit[1], 4),
                )

    def embedded(z):
        return any(p.distance(z) <= EPS for p in pads) or any(
            abs(z - point(v["at"])) <= v["diameter"] / 2 + EPS for v in vias
        )

    # Only flag a direct branch spur when this layer has known terminal evidence.
    if pads or vias:
        for a, b, line in lines:
            for tip, junction in ((a, b), (b, a)):
                if len(nodes[tip]) != 1 or embedded(tip):
                    continue
                if len(nodes[junction]) >= 3:
                    add("trace_stub", net, tip, layer=layer, end=xy(junction), line=line["id"])

    centers = {point(v["at"]): v for v in vias}
    for a, b, line in lines:
        if (
            a in centers
            and b in centers
            and abs(b - a) <= 2 * max(centers[z]["diameter"] for z in (a, b))
        ):
            add(
                "close_via_pair",
                net,
                a,
                end=xy(b),
                layer=layer,
                line=line["id"],
                vias=[centers[z]["id"] for z in (a, b)],
                lengthMil=round(abs(b - a), 4),
            )
        if abs(b - a) >= options.short_widths * line["width"] - EPS:
            continue
        if any(not p.polygon and max(p.distance(a), p.distance(b)) <= EPS for p in pads) or any(
            max(abs(a - point(v["at"])), abs(b - point(v["at"]))) <= v["diameter"] / 2 + EPS
            for v in vias
        ):
            counts["internalShort"] += 1
            continue
        add(
            "short_segment",
            net,
            a,
            layer=layer,
            line=line["id"],
            end=xy(b),
            lengthMil=round(abs(b - a), 4),
            widthMil=line["width"],
        )

    for z, rays in nodes.items():
        directions = []
        for ray, _ in rays:
            if not any(abs(ray - other) <= EPS for other in directions):
                directions.append(ray)
        if len(directions) < 2:
            continue
        ids = sorted({line_id for _, line_id in rays})
        angle = min(
            math.degrees(math.acos(max(-1, min(1, (a * b.conjugate()).real))))
            for a, b in combinations(directions, 2)
        )
        if len(directions) >= 3:
            counts["branches"] += 1
            for v in vias:
                distance = abs(z - point(v["at"]))
                if distance <= options.branch_diameters * v["diameter"] + EPS:
                    add(
                        "branch_near_via",
                        net,
                        z,
                        layer=layer,
                        via=v["id"],
                        viaAt=v["at"],
                        insideCopperDisk=distance <= v["diameter"] / 2,
                        centerMil=round(distance, 4),
                        diameterMil=v["diameter"],
                        minAngleDeg=round(angle, 2),
                        arms=len(directions),
                        lines=ids,
                    )
        if embedded(z):
            continue
        if angle < 89 or (len(directions) == 2 and angle <= 91):
            add(
                "acute" if angle < 89 else "right_angle",
                net,
                z,
                layer=layer,
                minAngleDeg=round(angle, 2),
                arms=len(directions),
                lines=ids,
            )


def review(snapshot, options):
    if snapshot["unit"] != "mil":
        raise ValueError("expected mil")
    if not all(
        number(x) and x >= 0 for x in [options.via_gap, options.short_widths, options.branch_diameters]
    ):
        raise ValueError("thresholds must be finite and nonnegative")
    for field in ("pads", "lines", "vias", "silk"):
        if not isinstance(snapshot[field], list):
            raise ValueError(f"expected array: {field}")
    issues, pads, vias = [], [], []
    skipped, counts = Counter(), Counter()

    def add(code, net, z, **details):
        issues.append(dict(code=code, net=net, at=xy(z), **details))

    for raw in snapshot["pads"]:
        pad = Pad.read(raw)
        if pad:
            pads.append(pad)
        else:
            skipped["padShape"] += 1
    for via in snapshot["vias"]:
        point(via["at"])
        if via["type"] != 0:
            skipped["viaType"] += 1
            continue
        if not all(map(number, [via["diameter"], via["hole"]])) or not 0 < via["hole"] < via["diameter"]:
            raise ValueError("invalid via geometry")
        vias.append(via)
    copper_checks(pads, vias, snapshot["silk"], options.via_gap, add, skipped)
    groups = defaultdict(list)
    for line in snapshot["lines"]:
        a, b = point(line["a"]), point(line["b"])
        if not number(line["width"]) or line["width"] <= 0 or a == b:
            raise ValueError("invalid trace geometry")
        if not line["net"]:
            skipped["unnamedLine"] += 1
            continue
        groups[line["net"], line["layer"]].append((a, b, line))
    check_redundancy(groups, vias, add)
    for (net, layer), lines in groups.items():
        check_group(
            net,
            layer,
            lines,
            [p for p in pads if p.net == net and p.layer in (layer, 12)],
            [v for v in vias if v["net"] == net],
            options,
            add,
            counts,
        )
    # Surface locations with multiple independent findings before isolated style hints.
    by_via = defaultdict(list)
    for item in issues:
        if "via" in item:
            by_via[item["via"]].append(item["code"])
    clusters = [
        dict(via=v["id"], at=v["at"], net=v["net"], codes=sorted(set(by_via[v["id"]])))
        for v in vias
        if len(set(by_via[v["id"]])) > 1
    ]
    issues.sort(key=lambda i: {"drill_pad": 0, "acute": 1, "branch_near_via": 2}.get(i["code"], 3))
    coverage = {key: len(snapshot[key]) for key in ("pads", "lines", "vias", "silk")}
    by_code = Counter(i["code"] for i in issues)
    return dict(
        unit="mil",
        advisory=True,
        coverage=coverage,
        skipped=skipped,
        thresholds=dict(
            viaGapMil=options.via_gap,
            shortWidths=options.short_widths,
            branchDiameters=options.branch_diameters,
        ),
        counts=counts,
        clusters=clusters,
        byCode=by_code,
        hints={k: HINTS[k] for k in by_code},
        issues=issues,
    )


def defaults():
    return argparse.Namespace(via_gap=8, short_widths=1, branch_diameters=1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, help="offline geometry.js routing value JSON")
    for key in ("session", "project", "pcb"):
        parser.add_argument("--" + key)
    parser.add_argument("--via-gap", type=float, help="mil, review margin")
    parser.add_argument("--short-widths", type=float)
    parser.add_argument("--branch-diameters", type=float)
    parser.set_defaults(**vars(defaults()))
    args = parser.parse_args()
    try:
        identity = (args.session, args.project, args.pcb)
        if args.snapshot:
            if any(identity):
                parser.error("do not mix snapshot with a live session")
            snapshot = json.loads(args.snapshot.read_text(encoding="utf-8-sig"))
        else:
            if not all(identity):
                parser.error("provide --session --project --pcb or --snapshot")
            proc = subprocess.run(
                [
                    "lceda-pro",
                    "invoke",
                    "--session",
                    args.session,
                    "--timeout",
                    "120000",
                    "--code-file",
                    str(Path(__file__).with_name("geometry.js")),
                    "--args",
                    json.dumps(dict(project=args.project, pcb=args.pcb, routing=True)),
                ],
                capture_output=True,
                timeout=135,
            )
            if proc.returncode:
                raise ValueError((proc.stderr or proc.stdout).decode("utf-8", "replace")[:600])
            reply = json.loads(proc.stdout)
            if reply.get("ok") is not True:
                raise ValueError(reply.get("error", "invoke failed"))
            snapshot = reply["value"]
        report = review(snapshot, args)
    except (
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        OverflowError,
        OSError,
        subprocess.TimeoutExpired,
    ) as exc:
        print(json.dumps({"error": str(exc)}))
        return 2
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return int(bool(report["issues"] or report["skipped"] or not report["coverage"]["lines"]))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
