"""Layer-specific contact analysis for conservative local routing."""

from collections import defaultdict
from itertools import combinations

from routing import EPS, Pad, point, xy


def nearest(z, a, b):
    return a + (b - a) * max(0, min(1, ((z - a) / (b - a)).real))


def intersects(a, b, c, d):
    def side(p, q, z):
        return ((z - p) / (q - p)).imag

    return side(a, b, c) * side(a, b, d) < 0 and side(c, d, a) * side(c, d, b) < 0


def segment_gap(a, b, c, d):
    if intersects(a, b, c, d):
        return 0
    return min(abs(z - nearest(z, p, q)) for z, p, q in ((a, c, d), (b, c, d), (c, a, b), (d, a, b)))


def pad_gap(pad, a, b):
    """Centerline to pad copper. Rounded shapes are swept rectangles."""
    if min(pad.distance(a), pad.distance(b)) <= 0:
        return 0
    if pad.polygon:
        vertices = pad.polygon
    else:
        a, b = (a - pad.center) / pad.axis, (b - pad.center) / pad.axis
        x, y = pad.w - pad.radius, pad.h - pad.radius
        vertices = [complex(i, j) for i, j in ((x, y), (-x, y), (-x, -y), (x, -y), (x, y))]
    return (
        min(
            segment_gap(a, b, c, d) if c != d else abs(c - nearest(c, a, b))
            for c, d in zip(vertices, vertices[1:])
        )
        - pad.radius
    )


def trace_clear(board, patch, clearance):
    for line in patch["new"]:
        a, b = point(line["a"]), point(line["b"])
        for old in board["lines"]:
            if old["layer"] != line["layer"] or old["net"] == line["net"]:
                continue
            threshold = clearance + (line["width"] + old["width"]) / 2
            if segment_gap(a, b, point(old["a"]), point(old["b"])) + EPS < threshold:
                return False
        for raw in board["pads"]:
            if raw["net"] == line["net"] or raw["layer"] not in (line["layer"], 12):
                continue
            pad = Pad.read(raw)
            if not pad or pad_gap(pad, a, b) + EPS < clearance + line["width"] / 2:
                return False
        for via in board["vias"]:
            if via["net"] == line["net"]:
                continue
            z = point(via["at"])
            if abs(z - nearest(z, a, b)) + EPS < clearance + (via["diameter"] + line["width"]) / 2:
                return False
    return True


class Topology:
    """Stay on one net/layer. Never cut through a contact not represented by an endpoint."""

    def __init__(self, board, net, layer):
        self.layer = layer
        self.adjacent = defaultdict(list)
        self.lines = {}
        self.ends = {}
        self.incident = defaultdict(list)
        self.stops = defaultdict(set)
        self.blocked = defaultdict(set)
        for line in board["lines"]:
            if line["net"] != net:
                continue
            u, v = [(line["layer"], point(line[k])) for k in ("a", "b")]
            self.adjacent[u].append((v, line["id"]))
            self.adjacent[v].append((u, line["id"]))
            if line["layer"] != layer:
                continue
            key = line["id"]
            self.lines[key] = line
            self.ends[key] = tuple(point(line[name]) for name in ("a", "b"))
            for z in self.ends[key]:
                self.incident[z].append(key)
            if line.get("locked") is not False:
                self.blocked[key].add("locked")
        for z, ids in self.incident.items():
            if len(ids) != 2:
                self.stops[z].add("branch" if len(ids) > 2 else "terminal")
            if len({self.lines[k]["width"] for k in ids}) > 1:
                self.stops[z].add("width")
        for k, l in combinations(self.lines, 2):
            a, b = self.ends[k]
            c, d = self.ends[l]
            common = {a, b} & {c, d}
            if common:
                z = next(iter(common))
                if len(common) == 1 and ((a + b - 2 * z) / (c + d - 2 * z)).real <= 0:
                    continue
                if len(common) == 1 and abs(((a + b - 2 * z) / (c + d - 2 * z)).imag) > EPS:
                    continue
            if segment_gap(a, b, c, d) <= (self.lines[k]["width"] + self.lines[l]["width"]) / 2 + EPS:
                self.blocked[k].add("implicit_contact")
                self.blocked[l].add("implicit_contact")
        pads = [Pad.read(p) for p in board["pads"] if p["net"] == net and p["layer"] in (layer, 12)]
        vias = [v for v in board["vias"] if v["net"] == net]
        # A fixed via can close a loop through the opposite side of the board.
        for via in vias:
            z = point(via["at"])
            self.adjacent[1, z].append(((2, z), None))
            self.adjacent[2, z].append(((1, z), None))
        for key, (a, b) in self.ends.items():
            for via in vias:
                center = point(via["at"])
                self.contact(
                    key,
                    "via:" + via["id"],
                    lambda z: abs(z - center) - via["diameter"] / 2,
                    abs(center - nearest(center, a, b)) - via["diameter"] / 2,
                )
            for pad in pads:
                self.contact(key, "pad:" + pad.ref, pad.distance, pad_gap(pad, a, b))
            for z in (a, b):
                self.stops[z].update(self.blocked[key])

    def contact(self, key, tag, distance, gap):
        a, b = self.ends[key]
        attached = [z for z in (a, b) if distance(z) <= EPS]
        for z in attached:
            self.stops[z].add(tag)
        if len(attached) == 2 or (not attached and gap <= self.lines[key]["width"] / 2 + EPS):
            self.blocked[key].add("interior_" + tag)

    def on_cycle(self, key):
        """Look for an alternate route even beyond protected nodes or the edit radius."""
        start, end = [(self.layer, z) for z in self.ends[key]]
        stack, visited = [start], {start}
        while stack:
            for node, edge in self.adjacent[stack.pop()]:
                if edge == key or node in visited:
                    continue
                if node == end:
                    return True
                visited.add(node)
                stack.append(node)
        return False

    def chain(self, key, focus, radius):
        if self.on_cycle(key):
            return dict(start=key, blocked=["cycle"])
        if self.blocked[key]:
            return dict(start=key, blocked=sorted(self.blocked[key]))
        ids = [key]
        path = list(self.ends[key])
        reasons = []
        for _ in range(2):
            while not self.stops[path[-1]]:
                z = path[-1]
                other = next(k for k in self.incident[z] if k != ids[-1])
                a, b = self.ends[other]
                end = b if a == z else a
                if end in path:
                    return dict(start=key, blocked=["cycle"])
                if len(ids) >= 8 or abs(end - focus) > radius:
                    break
                ids.append(other)
                path.append(end)
            reasons.append(sorted(self.stops[path[-1]]) or ["boundary"])
            ids.reverse()
            path.reverse()
        if any(abs(z - focus) > radius for z in path):
            return dict(start=key, blocked=["outside_radius"])
        nodes = [dict(at=xy(z), incident=sorted(self.incident[z])) for z in path]
        for node, why in zip((nodes[0], nodes[-1]), reversed(reasons)):
            node["protected"] = why
        return dict(start=key, lines=ids, nodes=nodes, width=self.lines[key]["width"])
