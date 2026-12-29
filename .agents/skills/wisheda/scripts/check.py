"""Check an independent pin list offline or audit one live EDA stage."""
import argparse
from collections import Counter
import json
from pathlib import Path
import subprocess
import sys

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


def run(args):
    rows = json.loads(args.expected.read_text(encoding="utf-8-sig"))
    pins = inspect_pins(rows)
    if args.stage == "pins":
        if args.project or args.session:
            raise ValueError("pins 仅离线查表，实测请指定 schematic 或 board")
        return 0, dict(stage="pins", expected=pins,
                       next="仅表结构通过。核对单脚网络、NC 依据及完整性，冻结预期后绘图。")
    if not args.session or not args.project:
        raise ValueError("需要 --session 和 --project，请按工程路径独立核对两个 ID")
    payload = dict(project=args.project, scope=args.stage, expected=rows)
    proc = subprocess.run(["lceda-pro", "invoke", "--session", args.session, "--timeout", "120000",
                           "--code-file", str(Path(__file__).with_name("audit.js")),
                           "--args", json.dumps(payload, separators=(",", ":"))],
                          capture_output=True, timeout=135)
    if proc.returncode:
        raise ValueError((proc.stderr or proc.stdout).decode("utf-8", "replace")[:600])
    return evaluate(json.loads(proc.stdout), args.stage, pins)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=["pins", "schematic", "board"])
    parser.add_argument("expected", type=Path)
    parser.add_argument("--session")
    parser.add_argument("--project")
    try:
        code, result = run(parser.parse_args())
    except (ValueError, TypeError, KeyError, OSError, subprocess.TimeoutExpired) as exc:
        code, result = 2, dict(error=str(exc), next="未取得有效结果。检查输入和会话，超时先查现状。")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return code


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
