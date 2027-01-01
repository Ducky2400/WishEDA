"""Generate bounded translation candidates for the existing offline placement trial."""
import argparse
import json
from pathlib import Path

import floorplan
from placement import require
from review import distinct_keys
from routing import number


def search(snapshot, plan, step, passes):
    require(number(step) and step > 0 and type(passes) is int and 1 <= passes <= 10, "bad search bounds")
    floorplan.compare(snapshot, plan)
    cases = dict(plan["cases"])
    require(plan["movable"], "no movable parts")
    def score(moves):
        result = floorplan.evaluate(snapshot, plan, moves)
        return (len(result["issues"]), len(result["pending"]), result["obstructed"],
                result["weighted"], result["hpwl"])
    moves = min(cases.values(), key=score)
    best = score(moves)
    for i in range(passes):
        before = best
        for ref in sorted(plan["movable"]):
            x, y, angle = moves.get(ref, [0, 0, 0])
            for dx, dy in ((1,0), (-1,0), (0,1), (0,-1), (1,1), (1,-1), (-1,1), (-1,-1)):
                candidate = dict(moves, **{ref: [x+dx*step, y+dy*step, angle]})
                rank = score(candidate)
                if rank < best:
                    moves, best = candidate, rank
        if before == best:
            break
        key = f"search-{i+1}"
        require(key not in cases, "reserved case name")
        cases[key] = moves
    return dict(plan, cases=cases)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("snapshot", "plan", "output"):
        parser.add_argument(key, type=Path)
    parser.add_argument("--step", type=float, required=True)
    parser.add_argument("--passes", type=int, default=2)
    args = parser.parse_args()
    try:
        snapshot, plan = [json.loads(p.read_text("utf-8-sig"), object_pairs_hook=distinct_keys)
                          for p in (args.snapshot, args.plan)]
        result = search(snapshot, plan, args.step, args.passes)
        report = floorplan.compare(snapshot, result)
        data = json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2)
        with args.output.open("x", encoding="utf-8") as f:
            f.write(data)
        print(json.dumps(dict(shortlist=report["shortlist"], visualReviewRequired=True)))
        raise SystemExit(int(not report["ranked"]))
    except (OSError, KeyError, TypeError, ValueError, AttributeError, OverflowError) as exc:
        parser.error(str(exc))
