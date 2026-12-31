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
    if not isinstance(data, dict) or set(data) - {"sources"} != {"wish", "constraints", "locked"}:
        raise ValueError("expected wish, constraints, locked and optional sources")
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
    sources = data.get("sources", {})
    if not isinstance(sources, dict) or any(
        k not in values or not isinstance(v, str) or not v.strip() for k, v in sources.items()
    ):
        raise ValueError("sources must map known constraint names to non-empty references")
    return data


def review(candidate, base=None, retire=()):
    values = candidate["constraints"]
    pending = sorted(k for k, v in values.items() if v is None)
    conflicts = {}
    report = {"pending": pending, "conflicts": conflicts}
    if retire and (not base or len(set(retire)) != len(retire)):
        raise ValueError("retired keys need a baseline and must be unique")
    if base:
        added = sorted(values.keys() - base["constraints"].keys())
        locked = sorted(set(candidate["locked"]) - set(base["locked"]))
        if added:
            report["added"] = added
        if locked:
            report["newLocks"] = locked
        old, new = base.get("sources", {}), candidate.get("sources", {})
        # A design suggestion can become a supposed user requirement without changing its value.
        refs = {k: {"before": old.get(k), "after": new.get(k)}
                for k in sorted(values.keys() & base["constraints"].keys()) if old.get(k) != new.get(k)}
        if refs:
            report["sourceChanges"] = refs
        removed = base["constraints"].keys() - values.keys() - set(base["locked"])
        if not set(retire) <= removed:
            raise ValueError("only removed, unlocked baseline keys can be retired")
        for key in sorted(removed - set(retire)):
            conflicts[key] = "omitted"
        if retire:
            report["retired"] = sorted(retire)
        changed = {}
        for key, before in base["constraints"].items():
            if key not in values or before is None or key in base["locked"]:
                continue
            after = values[key]
            if before != after or isinstance(before, bool) != isinstance(after, bool):
                changed[key] = {"before": before, "after": after}
        if changed:
            report["changed"] = changed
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
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--base", type=Path)
    parser.add_argument("--retire", action="append", default=[], metavar="KEY",
                        help="record an intentionally withdrawn, unlocked requirement")
    args = parser.parse_args()
    try:
        report = review(read_brief(args.candidate), read_brief(args.base) if args.base else None, args.retire)
    except (OSError, ValueError) as exc:
        print(json.dumps({"error": str(exc)}))
        return 2
    print(json.dumps(report, sort_keys=True))
    return int(bool(report["pending"] or report["conflicts"]))


if __name__ == "__main__":
    sys.exit(main())
