"""Check a push-pull comparator with two resistive input nodes and one variable resistor."""

import argparse
import itertools
import json
from pathlib import Path
import sys

from check import inspect_pins
from design_rules import pin, require
from review import distinct_keys
from routing import number


def analyze(model, rows):
    inspect_pins(rows)
    nets = {(ref, p): net for ref, p, net in rows}
    roles = model["pins"]
    require(set(roles) == {"supply", "ground", "plus", "minus", "output"}, "invalid pin roles")
    lookup = {nets[pin(p)]: role for role, p in roles.items()}
    require(len(lookup) == 5 and all(lookup), "missing or shorted comparator pins")
    supply, lo, hi = (model[k] for k in ("supplyV", "lowV", "highV"))
    require(all(map(number, [supply, lo, hi])) and 0 <= lo < hi <= supply, "invalid output swing")
    require(model["risingOhmOutput"] in ("high", "low"), "invalid polarity")
    used = set()

    def branch(a, b):
        require(a != b and not used.intersection([a, b]), "duplicate branch pin")
        used.update([a, b])
        x, y = [lookup[nets[pin(p)]] for p in (a, b)]
        if y in ("plus", "minus"):
            x, y = y, x
        require(x in ("plus", "minus") and y in ("supply", "ground", "output"), "unsupported branch")
        return x, y

    variable, rail = branch(*model["sensor"])
    require(rail != "output", "sensor must return to a supply rail")
    fixed = []
    for a, b, ohm, tol in model["resistors"]:
        require(
            number(ohm) and ohm > 0 and number(tol) and 0 <= tol < 1, "invalid resistance or tolerance"
        )
        require(pin(a)[0] == pin(b)[0], "resistor pins must belong to one device")
        fixed.append((*branch(a, b), ohm, tol))
    require(1 <= len(fixed) <= 12, "expected 1 to 12 resistors")
    # Keep the polarity proof independent of the unknown sensor resistance.
    feedback = {x for x, y, _, _ in fixed if y == "output"}
    if feedback != {"plus"}:
        return dict(
            passed=False,
            reason="negative_feedback" if feedback == {"minus"} else "missing_or_mixed_feedback",
        )
    target = "minus" if variable == "plus" else "plus"
    direction = "high" if (rail == "ground") == (variable == "plus") else "low"
    if direction != model["risingOhmOutput"]:
        return dict(passed=False, reason="opposite_polarity", risingOhmOutput=direction)

    def solve(output, signs):
        volts = {"ground": 0, "supply": supply, "output": output}
        g = {"plus": 0.0, "minus": 0.0}
        current = g.copy()
        for (x, y, r, t), sign in zip(fixed, signs):
            conductance = 1 / (r * (1 + t * sign))
            g[x] += conductance
            current[x] += volts[y] * conductance
        require(all(g.values()), "floating input")
        threshold = current[target] / g[target]
        denominator = threshold * g[variable] - current[variable]
        if not denominator:
            return None
        resistance = (volts[rail] - threshold) / denominator
        if not number(resistance) or resistance <= 0:
            return None
        return resistance, threshold

    states = (lo, hi) if direction == "high" else (hi, lo)

    def pair(signs):
        return [solve(out, signs) for out in states]

    nominal = pair([0] * len(fixed))
    corners = [pair(s) for s in itertools.product((-1, 1), repeat=len(fixed))]
    if any(not up or not down or up[0] <= down[0] for up, down in [nominal] + corners):
        return dict(passed=False, reason="unreachable_or_unordered_trip")
    result = dict(passed=True, feedback="positive", risingOhmOutput=direction, cornerCount=len(corners))
    for i, key in enumerate(("risingOhm", "fallingOhm")):
        values = [p[i][0] for p in corners]
        result[key] = dict(
            nominal=nominal[i][0], inputV=nominal[i][1], minCorner=min(values), maxCorner=max(values)
        )
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", type=Path)
    parser.add_argument("pins", type=Path)
    args = parser.parse_args()
    try:
        result = analyze(
            *(
                json.loads(p.read_text(encoding="utf-8-sig"), object_pairs_hook=distinct_keys)
                for p in (args.model, args.pins)
            )
        )
    except (ValueError, TypeError, KeyError, OSError, ArithmeticError) as exc:
        print(json.dumps(dict(error=str(exc))))
        return 2
    print(json.dumps(result, indent=2, allow_nan=False))
    return int(not result["passed"])


if __name__ == "__main__":
    sys.exit(main())
