"""Check an independent pin list offline or audit one live EDA stage."""
import argparse
from collections import Counter
import json
import math
from pathlib import Path
import subprocess
import sys

from design_rules import DIMENSIONS, inspect_design, load_rules

ACTIONS = {
    "intent": "按 intentDifferences 查手册和原始预期，查明差异来源再修正，禁止照抄实测网络。",
    "schematic_drc": "按 schematic.details 排查属性、悬空和连接。不要降低规则。",
    "overlap": "核对图页、重叠与漏检器件，移动后复核连线。",
    "netlist": "按 differences 核对位号、封装脚号和转板同步。先备份再更新 PCB。",
    "pcb_drc": "按 layout.details 定位违规图元，修正间距或连接后重铺铜。",
    "ratlines": "读取完整飞线及两端焊盘，查断线和孤岛，重铺后复查。",
}


def inspect_pins(rows):
    if not isinstance(rows, list) or not rows:
        raise ValueError("预期表必须是非空数组")
    seen, nc, nets = set(), [], Counter()
    for i, row in enumerate(rows, 1):
        if (not isinstance(row, list) or len(row) != 3 or
                not all(isinstance(x, str) and x == x.strip() for x in row)
                or not row[0] or not row[1]):
            raise ValueError(f"第 {i} 行需要位号、脚号、网络名三个字符串，只有网络名可空")
        ref, pin, net = row
        if (ref, pin) in seen:
            raise ValueError(f"第 {i} 行重复引脚 {ref}.{pin}")
        seen.add((ref, pin))
        if net:
            nets[net] += 1
        else:
            nc.append([ref, pin])
    return dict(components=len({ref for ref, _ in seen}), pins=len(rows),
                nc=nc, singletons=sorted(net for net in nets if nets[net] == 1))


def evaluate(reply, stage, pins):
    if not isinstance(reply, dict) or reply.get("ok") is not True:
        raise ValueError(str(reply.get("error", "invoke 失败") if isinstance(reply, dict) else "响应格式错误"))
    r = reply.get("value")
    if not isinstance(r, dict) or r.get("scope") != stage:
        raise ValueError("审核阶段不匹配")
    issues = r.get("blockers")
    if (not isinstance(issues, list) or any(k not in ACTIONS for k in issues)
            or r.get("checksPassed") is not (len(issues) == 0)
            or not isinstance(r.get("intentDifferences"), list)):
        raise ValueError("审核证据缺失或状态冲突，请核对 audit.js 版本和独立预期")
    if issues:
        step = ACTIONS[issues[0]] + f"修复后重新运行 {stage}。"
    else:
        if (r.get("uniquePins") != pins["pins"] or r["intentDifferences"] != []
                or r["overlap"]["checkedCount"] != pins["components"]
                or r["schematic"]["strict"] is not True or r["schematic"]["details"] != []
                or r["overlap"]["uncheckedComponents"] != [] or r["overlap"]["overlaps"] != []
                or stage == "board" and (r["layout"]["strict"] is not True
                    or r["layout"]["details"] != [] or r["differences"] != [] or r["ratlines"] != 0)):
            raise ValueError("通过标志与审核证据不符")
        step = ("核对 NC、封装和值，目视审图。仅在任务包含 PCB 时转板。" if stage == "schematic"
                else "确认保存重开复验，另查文件格式、两面图像与制造输出。实物验证单列。")
    return int(bool(issues)), dict(stage=stage, next=step, expected=pins, report=r)


def combine(result, stages, spec):
    manual = spec["manual"]
    code, output = result
    output["design"] = dict(stages=stages, manual=manual, coverage={
        key: list(spec[key]) for key in ("paths", "separate", "power", "constraints")
    })
    report = output.get("report")
    if report:
        report["edaChecksPassed"] = report["checksPassed"]
    first = next((f for stage in stages for f in stage["failures"]), None)
    if first:
        code = 1
        if report:
            report["checksPassed"] = False
            report["blockers"].insert(0, "design")
        output["next"] = f"先复核 {first['rule']} ({first['code']})，查看 design.stages，并按接口和手册修正后重跑。"
    if manual:
        output["next"] += " 另有人工复核项，见 design.manual。"
    if stages[0].get("unreferencedPins"):
        output["next"] += " 核对未被规则引用的有网引脚，见 design.stages[0].unreferencedPins。"
    output["automatedPassed"] = code == 0
    return code, output


def run(args):
    rows = json.loads(args.expected.read_text(encoding="utf-8-sig"))
    pins = inspect_pins(rows)
    rules, brief_path = getattr(args, "rules", None), getattr(args, "brief", None)
    if not rules and not brief_path and args.expected.with_name("rules.json").is_file():
        rules = args.expected.with_name("rules.json")
        brief_path = args.expected.with_name("brief.json")
    if bool(rules) != bool(brief_path):
        raise ValueError("--rules 和 --brief 需成对提供")
    if rules:
        spec, brief = load_rules(rules, brief_path)
        stages = [inspect_design(spec, brief, rows, "pins")]
    if args.stage == "pins":
        if args.project or args.session:
            raise ValueError("pins 仅离线查表，实测请指定 schematic 或 board")
        result = 0, dict(stage="pins", expected=pins,
                       next="仅表结构通过。核对单脚网络、NC 依据及完整性，冻结预期后绘图。")
        if rules:
            result[1]["next"] = "核对 coverage 是否覆盖全部接口与电源入口，保留独立规则和预期表。"
            return combine(result, stages, spec)
        result[1]["design"] = None
        result[1]["next"] += " 未提供规则，未查功能、电源与需求。"
        return result
    if not args.session or not args.project:
        raise ValueError("需要 --session 和 --project，请按工程路径独立核对两个 ID")
    payload = dict(project=args.project, scope=args.stage, expected=rows)
    if rules:
        payload.update(design=True, measureBoard=any(
            r[1] in DIMENSIONS for r in spec["constraints"].values()))
    proc = subprocess.run(["lceda-pro", "invoke", "--session", args.session, "--timeout", "120000",
                           "--code-file", str(Path(__file__).with_name("audit.js")),
                           "--args", json.dumps(payload, separators=(",", ":"))],
                          capture_output=True, timeout=135)
    if proc.returncode:
        raise ValueError((proc.stderr or proc.stdout).decode("utf-8", "replace")[:600])
    result = evaluate(json.loads(proc.stdout), args.stage, pins)
    if not rules:
        result[1]["design"] = None
        result[1]["next"] += " 未提供规则，未查功能、电源与需求。"
        return result
    report = result[1]["report"]
    for stage in (["schematic", "board"] if args.stage == "board" else ["schematic"]):
        evidence = report.pop(stage + "Evidence")
        inspect_pins(evidence["pins"])
        spans = evidence.get("spans")
        if spans is not None and (not isinstance(spans, list) or len(spans) != 2 or
                                  not all(type(x) in (int, float) and math.isfinite(x) and x > 0 for x in spans)):
            raise ValueError("无效板框尺寸")
        stages.append(inspect_design(spec, brief, evidence["pins"], stage, evidence["parts"], spans))
    return combine(result, stages, spec)


def digest(result, code):
    """Keep long evidence on disk. Never turn missing rules into a positive verdict."""
    pins, design = result["expected"], result["design"]
    short = dict(stage=result["stage"], exitCode=code, components=pins["components"], pins=pins["pins"],
                 nc=len(pins["nc"]), singletons=len(pins["singletons"]), rules="not_checked",
                 blockers=result.get("report", {}).get("blockers", []), next=result["next"])
    if design:
        stages = design["stages"]
        short.update(rules="checked", manual=len(design["manual"]), deferred=len(stages[-1]["deferred"]),
                     unreferencedPins=stages[0].get("unreferencedPins", {}).get("count", 0),
                     failures=sum(len(s["failures"]) for s in stages))
        for stage in stages:
            if stage["failures"]:
                short["firstFailure"] = stage["stage"]
                break
    return short


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=["pins", "schematic", "board"])
    parser.add_argument("expected", type=Path)
    parser.add_argument("--brief", type=Path)
    parser.add_argument("--rules", type=Path)
    parser.add_argument("--session")
    parser.add_argument("--project")
    parser.add_argument("--report", type=Path, help="write full JSON to a new file and print a short summary")
    args = parser.parse_args()
    try:
        if args.report and args.report.exists():
            raise ValueError("报告已存在，请使用新文件名")
        code, result = run(args)
        if args.report:
            with args.report.open("x", encoding="utf-8") as output:
                json.dump(result, output, ensure_ascii=False, indent=2)
            result = digest(result, code)
    except (ValueError, TypeError, KeyError, OSError, subprocess.TimeoutExpired) as exc:
        code, result = 2, dict(error=str(exc), next="未取得有效结果。检查输入和会话，超时先查现状。")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return code


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
