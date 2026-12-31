"""Independent interface, power and brief checks over a logical pin table."""
from collections import defaultdict, deque
from itertools import permutations
import json
import operator
from pathlib import Path

from review import distinct_keys, read_brief

DIMENSIONS = {"x_mm", "y_mm", "short_mm", "long_mm"}
OPS = {"eq": operator.eq, "le": operator.le, "ge": operator.ge}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def name(value):
    return isinstance(value, str) and value.strip() == value and bool(value)


def pin(value):
    require(name(value) and value.count(".") == 1 and all(map(name, value.split("."))),
            f"需要 位号.脚号，收到 {value!r}")
    return tuple(value.split("."))


def group(values, minimum=2):
    require(isinstance(values, list) and len(values) >= minimum, "端点组过短")
    for value in values:
        pin(value)
    require(len(set(values)) == len(values), "端点组内重复引脚")
    return values


def load_rules(path: Path, brief_path: Path):
    spec = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=distinct_keys)
    brief = read_brief(brief_path)
    fields = {"paths", "separate", "power", "constraints", "manual"}
    require(isinstance(spec, dict) and not spec.keys() - fields, "未知规则字段")
    for k in fields:
        section = spec.setdefault(k, {})
        require(isinstance(section, dict) and all(map(name, section)), f"无效分组 {k}")
    require(any(spec[k] for k in fields - {"manual"}), "至少需要一项自动检查")
    for key, path_groups in spec["paths"].items():
        require(isinstance(path_groups, list) and path_groups, f"路径为空 {key}")
        for segment in path_groups:
            group(segment)
        for a, b in zip(path_groups, path_groups[1:]):
            require(pin(a[-1])[0] == pin(b[0])[0] and a[-1] != b[0],
                    f"{key} 相邻段须经过同一器件的两个不同引脚")
    for endpoints in spec["separate"].values():
        group(endpoints)
    for key, power in spec["power"].items():
        require(isinstance(power, dict) and not power.keys() - {"sources", "links", "loads"}, f"电源组错误 {key}")
        group(power.get("sources"), 1 if "loads" in power else 2)
        if "loads" in power:
            group(power["loads"], 1)
            require(not set(power["sources"]) & set(power["loads"]), f"{key} 输入和负载不能用同一引脚")
        links = power.setdefault("links", [])
        require(isinstance(links, list), f"{key} links 须为数组")
        for link in links:
            require(isinstance(link, list) and len(link) == 3 and link[2] in ("forward", "both"),
                    f"{key} 电源通路须写 [入口脚,出口脚,forward 或 both]")
            a, b = group(link[:2])
            require(pin(a)[0] == pin(b)[0], f"{key} 电源通路两脚必须属于同一器件")
    bindings, manual = spec["constraints"], spec["manual"]
    require(not (bindings.keys() & manual.keys()) and all(map(name, manual.values())), "人工项重复或无复核说明")
    require((bindings.keys() | manual.keys()) <= brief["constraints"].keys(), "引用不存在的需求键")
    for key, rule in bindings.items():
        require(isinstance(rule, list) and len(rule) >= 2 and rule[0] in OPS, f"{key} 比较式无效")
        op, metric, *args = rule
        limit = brief["constraints"][key]
        if metric in DIMENSIONS:
            valid = not args
        elif metric == "count":
            valid = bool(args) and all(map(name, args)) and len(set(args)) == len(args)
        elif metric in ("net", "mpn"):
            valid = op == "eq" and len(args) == 1 and name(args[0])
            if valid and metric == "net":
                pin(args[0])
            require(limit is None or name(limit), f"{key} 需要非空文本")
            require(valid, f"{key} 需要 eq 和一个目标")
            continue
        else:
            raise ValueError(f"{key} 未知测量类型 {metric}")
        require(valid and (limit is None or type(limit) in (int, float) and limit >= 0),
                f"{key} 参数或非负数值错误")
    return spec, brief


def route(graph, start, end):
    queue = deque([(start, [])])
    seen = {start}
    while queue:
        node, trail = queue.popleft()
        if node == end:
            return trail
        for other, via in graph[node]:
            if other not in seen:
                queue.append((other, trail + [via]))
                seen.add(other)
    return None


def inspect_design(spec, brief, rows, stage, parts=None, spans=None):
    nets = {(ref, number): net for ref, number, net in rows}
    refs = {ref for ref, _ in nets}
    failures, measured, deferred = [], {}, []
    referenced = set()

    def resolve(key, endpoints):
        keys = [pin(p) for p in endpoints]
        referenced.update(keys)
        values = [nets.get(p) for p in keys]
        if not all(values):
            failures.append(dict(code="missing_or_nc", rule=key, pins=endpoints, nets=values))
            return None
        return values

    for key, segments in spec["paths"].items():
        used = set()
        for index, segment in enumerate(segments):
            values = resolve(key, segment)
            if not values:
                continue
            if len(set(values)) != 1:
                failures.append(dict(code="open_path", rule=key, segment=index+1, pins=segment, nets=values))
            elif values[0] in used:
                failures.append(dict(code="bypassed_stage", rule=key, segment=index+1, net=values[0]))
            used.add(values[0])
    for key, endpoints in spec["separate"].items():
        values = resolve(key, endpoints)
        if values and len(set(values)) != len(values):
            failures.append(dict(code="shorted_signals", rule=key, pins=endpoints, nets=values))

    for key, power in spec["power"].items():
        graph = defaultdict(list)
        for a, b, direction in power["links"]:
            pair = resolve(key, [a, b])
            if pair:
                x, y = pair
                if x == y:
                    failures.append(dict(code="bypassed_power_link", rule=key, pins=[a, b], net=x))
                    continue
                graph[x].append((y, [a, b]))
                if direction == "both":
                    graph[y].append((x, [b, a]))
        sources = power["sources"]
        for p in sources:
            resolve(key, [p])
        for load in power.get("loads", []):
            if not resolve(key, [load]):
                continue
            for source in sources:
                x, y = nets.get(pin(source)), nets[pin(load)]
                if x and route(graph, x, y) is None:
                    failures.append(dict(code="unpowered", rule=key, pins=[source, load], nets=[x, y]))
        for a, b in permutations(sources, 2):
            x, y = nets.get(pin(a)), nets.get(pin(b))
            if not x or not y or (x == y and a > b):
                continue
            trail = route(graph, x, y)
            if trail is not None:
                failures.append(dict(code="power_path" if trail else "power_tie", rule=key,
                                     pins=[a, b], nets=[x, y], via=trail))

    limits = brief["constraints"]
    for key in limits:
        if limits[key] is None:
            failures.append(dict(code="pending", rule=key))
        elif key not in spec["constraints"] and key not in spec["manual"]:
            failures.append(dict(code="unmapped", rule=key))
    for key, (op, metric, *args) in spec["constraints"].items():
        if (metric in DIMENSIONS and stage != "board") or (metric == "mpn" and stage == "pins"):
            deferred.append(key)
            continue
        if metric in DIMENSIONS:
            value = None
            if spans:
                x, y = spans
                value = {"x_mm": x, "y_mm": y, "short_mm": min(x, y), "long_mm": max(x, y)}[metric]
        elif metric == "count":
            value = sum(ref in refs for ref in args)
        elif metric == "mpn":
            value = (parts or {}).get(args[0])
        else:
            referenced.add(pin(args[0]))
            value = nets.get(pin(args[0]))
        measured[key] = value
        if value is None or value == "":
            failures.append(dict(code="no_measurement", rule=key, metric=metric))
        elif limits[key] is not None and not OPS[op](value, limits[key]):
            failures.append(dict(code="constraint", rule=key, actual=value, op=op, limit=limits[key]))
    result = dict(stage=stage, failures=failures, measured=measured, deferred=deferred)
    if stage == "pins":
        # Check the independent table once. Actual schematic/board differences have their own reports.
        gaps = sorted(k for k, net in nets.items() if net and k not in referenced)
        if gaps:
            result["unreferencedPins"] = dict(count=len(gaps), examples=gaps[:8])
    return result
