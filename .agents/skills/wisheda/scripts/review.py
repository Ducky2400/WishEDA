"""Read-only checks for a hardware brief and its optional baseline."""
import argparse
import json
import math
import sys
from pathlib import Path


def distinct_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate key: {key}")
        result[key] = value
    return result


def read_brief(path):
    data = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=distinct_keys)
    if not isinstance(data, dict) or set(data) != {"wish", "constraints", "locked"}:
        raise ValueError("expected wish, constraints and locked")
    if not isinstance(data["wish"], str) or not data["wish"].strip():
        raise ValueError("wish must be non-empty text")
    values = data["constraints"]
    if not isinstance(values, dict) or not values:
        raise ValueError("constraints must be a non-empty object")
    for name, value in values.items():
        if not name.strip() or name.strip() != name:
            raise ValueError(f"invalid constraint name: {name!r}")
        if isinstance(value, (dict, list)) or isinstance(value, float) and not math.isfinite(value):
            raise ValueError(f"expected a finite scalar or null: {name}")
        if isinstance(value, str) and not value.strip():
            raise ValueError(f"use null for missing values: {name}")
    locks = data["locked"]
    if not isinstance(locks, list) or any(not isinstance(k, str) or k not in values for k in locks):
        raise ValueError("locked must list known constraint names")
    if len(set(locks)) != len(locks):
        raise ValueError("duplicate lock")
    return data


def review(candidate, base=None):
    values = candidate["constraints"]
    pending = sorted(k for k, v in values.items() if v is None)
    conflicts = {}
    if base:
        for key in base["locked"]:
            before = base["constraints"][key]
            after = values.get(key)
            if key not in values:
                conflicts[key] = "removed"
            elif key not in candidate["locked"]:
                conflicts[key] = "unlocked"
            elif before is not None and (before != after or isinstance(before, bool) != isinstance(after, bool)):
                # Python considers True == 1, but they describe different requirements.
                conflicts[key] = "changed"
    return {"pending": pending, "conflicts": conflicts}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--base", type=Path)
    args = parser.parse_args()
    try:
        report = review(read_brief(args.candidate), read_brief(args.base) if args.base else None)
    except (OSError, ValueError) as exc:
        print(json.dumps({"error": str(exc)}))
        return 2
    print(json.dumps(report, sort_keys=True))
    return int(any(report.values()))


if __name__ == "__main__":
    sys.exit(main())
