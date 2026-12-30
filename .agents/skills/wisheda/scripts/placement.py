"""Check declared side-entry ports against straight PCB edges. Read-only, in mil."""

import argparse
from collections import defaultdict
import json
import math
from pathlib import Path

from review import distinct_keys
from routing import EPS, number, point


def require(ok, message):
    if not ok:
        raise ValueError(message)


def xy(z):
    return [z.real, z.imag]


def check_port(spec, pads):
    ref = spec["ref"]
    require(isinstance(ref, str) and ref.strip(), "missing ref")
    require(set(spec) <= {"ref", "edge", "inside", "front", "rear", "frontInsetMil"},
            f"{ref}: unexpected field")
    a, b = map(point, spec["edge"])
    require(abs(b - a) > EPS, f"{ref}: zero edge")
    tangent = (b - a) / abs(b - a)
    interior = ((point(spec["inside"]) - a) / tangent).imag
    require(abs(interior) > EPS, f"{ref}: inside on edge")
    outward = tangent * (-1j if interior > 0 else 1j)

    def center(names):
        require(isinstance(names, list) and names and all(
            isinstance(s, str) and s.strip() for s in names), f"{ref}: expected pin strings")
        require(len(set(names)) == len(names), f"{ref}: repeated pin")
        for pin in names:
            require(len(pads[ref, pin]) == 1, f"{ref}.{pin}: missing or ambiguous pad")
        return sum(pads[ref, pin][0] for pin in names) / len(names)

    rear, front = center(spec["rear"]), center(spec["front"])
    require(set(spec["rear"]).isdisjoint(spec["front"]), f"{ref}: shared anchor")
    require(abs(front - rear) > EPS, f"{ref}: coincident anchors")
    relative = (front - rear) / outward
    angle = abs(math.degrees(math.atan2(relative.imag, relative.real)))
    along = ((front - a) / tangent).real
    inset = ((a - front) / outward).real
    problems = []
    if angle > 0.1:  # Numerical allowance for rounded pad centers, not a mechanical tolerance.
        problems.append("inward" if angle > 90.1 else "off_axis")
    if not -EPS <= along <= abs(b - a) + EPS:
        problems.append("outside_edge_span")
    if "frontInsetMil" in spec:
        low, high = spec["frontInsetMil"]
        require(number(low) and number(high) and low <= high, f"{ref}: invalid inset limits")
        if not low - EPS <= inset <= high + EPS:
            problems.append("inset_out_of_range")
    else:
        problems.append("inset_unverified")
    return dict(ref=ref, rear=xy(rear), front=xy(front), outward=xy(outward),
                angleDeg=angle, frontInsetMil=inset, problems=problems)


def inspect(snapshot, plan):
    require(snapshot["unit"] == "mil" and isinstance(snapshot["pcb"], str)
            and snapshot["pcb"].strip() and snapshot["pcb"] == plan["pcb"], "check unit and PCB UUID")
    require(set(plan) == {"pcb", "ports"} and isinstance(plan["ports"], list)
            and plan["ports"], "expected pcb and nonempty ports")
    pads = defaultdict(list)
    for pad in snapshot["pads"]:
        pads[pad["ref"], pad["pin"]].append(point(pad["at"]))
    ports = [check_port(spec, pads) for spec in plan["ports"]]
    require(len({p["ref"] for p in ports}) == len(ports), "repeated port")
    return dict(pcb=plan["pcb"], unit="mil", ports=ports,
                manual=["anchor_mapping", "board_outline", "plug_clearance", "enclosure"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("plan", type=Path)
    args = parser.parse_args()
    try:
        report = inspect(*(json.loads(p.read_text(encoding="utf-8-sig"), object_pairs_hook=distinct_keys)
                           for p in (args.snapshot, args.plan)))
        print(json.dumps(report, allow_nan=False))
        return int(any(p["problems"] for p in report["ports"]))
    except (OSError, ValueError, TypeError, KeyError, OverflowError) as exc:
        print(json.dumps({"error": str(exc)}))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
