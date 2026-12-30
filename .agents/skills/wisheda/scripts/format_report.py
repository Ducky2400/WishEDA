"""Group strict editor diagnostics without rewriting project files."""

import argparse
from collections import defaultdict
import json
from pathlib import Path
import subprocess
import sys


def summarize(value):
    groups = defaultdict(list)
    for problem in value["problems"]:
        key = tuple(problem.get(k) for k in ("severity", "docType", "type", "code", "field"))
        groups[key].append(problem)
    totals = value["summary"]
    if type(value["ok"]) is not bool or value["ok"] != (totals["error"] == 0):
        raise ValueError("inconsistent validation status")
    rows = []
    for key, items in groups.items():
        rows.append(
            dict(
                zip(("severity", "document", "primitive", "code", "field"), key),
                count=len(items),
                firstLine=items[0].get("fileLine"),
                example=items[0]["message"],
            )
        )
    omitted = sum(totals[k] for k in ("error", "warning", "info")) - len(value["problems"])
    if omitted < 0:
        raise ValueError("invalid diagnostics count")
    return dict(
        strictPassed=value["ok"],
        summary=totals,
        omitted=omitted,
        groups=sorted(rows, key=lambda r: -r["count"]),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", nargs="+", type=Path)
    args = parser.parse_args()
    reports = []
    try:
        for path in args.files:
            raw = subprocess.check_output(
                [
                    "lceda-pro",
                    "format",
                    "validate",
                    "--file",
                    str(path.resolve(strict=True)),
                    "--max-problems",
                    "5000",
                ],
                timeout=120,
            )
            reply = json.loads(raw)
            if reply.get("ok") is not True:
                raise ValueError(str(reply.get("error")))
            reports.append(dict(file=str(path), **summarize(reply["value"])))
    except (KeyError, ValueError, TypeError, OSError, subprocess.SubprocessError) as exc:
        print(json.dumps(dict(error=str(exc))))
        return 2
    print(json.dumps(reports, ensure_ascii=False, indent=2))
    return int(any(not r["strictPassed"] for r in reports))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
