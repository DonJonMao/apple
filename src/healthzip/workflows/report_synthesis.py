"""Summaries derived from signed sets and qualified edges, never from prose."""

from collections import defaultdict
from itertools import pairwise

from healthzip.analytics.report_observations import effort_direction, exact_reserve
from healthzip.science.contracts import instant


def _numbers(values):
    return "→".join(f"{n:g}" for n in values)


def _date(p):
    return p["date"][5:].replace("-", "/")


def _vectors(points):
    return [p["value"] for p in points]


def _exclusion(points):
    if any(
        not p["comparison_eligible"] or p["value"] is None or p["unit"] != "repetitions"
        for p in points
    ):
        return "含非次数、缺项或执行受限的组"
    if len({p["session_exercise_id"] for p in points}) != 1 or not points[0]["session_exercise_id"]:
        return "动作实例无法唯一对应"
    if len({(p["load"], p["load_unit"], p["load_basis"]) for p in points}) != 1:
        return "组间负荷或口径不同"
    if any(p["condition"] != points[0]["condition"] for p in points):
        return "器械或执行条件不同"
    if [p["set_position"] for p in points] != list(range(1, len(points) + 1)):
        return "工作组位有缺失或重复"
    if any(p.get("planned_work_sets") not in (None, len(points)) for p in points):
        return "实际组位与计划不齐，含缺组或额外组"
    if any(instant(a["occurred_at"]) >= instant(b["occurred_at"]) for a, b in pairwise(points)):
        return "时刻或组序待核对"
    return ""


def _set_table(rows, inventory, marks, edges):
    sessions = defaultdict(dict)
    for row in rows:
        for ref in row["refs"]:
            p = inventory[ref]
            sessions[p["session_id"]][ref] = p
    runs = []
    previous = None
    for group in sorted(
        sessions.values(), key=lambda g: min(instant(p["occurred_at"]) for p in g.values())
    ):
        pts = sorted(group.values(), key=lambda p: p["set_position"] or 0)
        refs = [p["id"] for p in pts]
        positions = [p["set_position"] for p in pts]
        invalid = _exclusion(pts)
        reason = invalid
        if not reason and previous:
            if positions != previous["positions"]:
                reason = "组位集合不同，整场合计分开看"
            elif previous["total"] is None or not all(
                (a, b) in edges for a, b in zip(previous["refs"], refs, strict=True)
            ):
                reason = next(
                    (r["breaks"][ref] for ref in refs for r in rows if ref in r["breaks"]),
                    "前后条件待核对",
                )
        previous = dict(
            date=pts[0]["date"],
            refs=refs,
            positions=positions,
            values=_vectors(pts),
            loads=[marks[ref]["load"] for ref in refs],
            rir=[marks[ref]["rir_label"] for ref in refs],
            total=None if invalid else sum(_vectors(pts)),
            reason=reason,
            planned=all(p.get("planned_work_sets") for p in pts),
        )
        runs.append(previous)
    name = rows[0]["name"]
    table = dict(name=name, exercise_id=rows[0]["exercise_id"], rows=runs, note="")
    if not all(r["planned"] for r in runs):
        table["note"] = "仅统计已记录的组，无法确认应做组数。"
    if len(runs) < 2 or any(r["reason"] for r in runs) or len(runs[0]["values"]) < 2:
        return table
    first, last = runs[0]["values"], runs[-1]["values"]
    diff = [b - a for a, b in zip(first, last, strict=True)]
    table.update(delta=diff)
    totals = [r["total"] for r in runs]
    same = len(set(totals)) == 1
    table["constant"] = same
    table["steady"] = all(r["values"] == first for r in runs)
    note = (
        f"{len(runs)} 场每场均为 {totals[0]:g} 次"
        if same
        else f"{len(runs)} 场合计分别为 {_numbers(totals)} 次"
    )
    if table["steady"]:
        note += f"，{len(first)} 组各自持平。"
    else:
        prefix = "首组" if len(first) == 2 else f"前 {len(first) - 1} 组合计"
        note += f"。首场到末场，{prefix} {sum(first[:-1]):g}→{sum(last[:-1]):g} 次，末组 {first[-1]:g}→{last[-1]:g} 次。"
        if same and diff[-1] < 0 and diff[0] > 0:
            note += "完成次数更集中在前面。"
        table["changes"] = "各组变化 " + "、".join(f"{v:+g}" if v else "0" for v in diff) + " 次。"
    table["note"] += note
    return table


def _reserve(points):
    if len(points) < 2 or points[0]["unit"] != "repetitions":
        return ""
    reps = _vectors(points)
    fixed = len(set(reps)) == 1
    if not fixed and not all(a <= b for a, b in pairwise(reps)):
        return ""
    exact = [v for p in points if (v := exact_reserve(p)) is not None]
    count = len(points)
    if len(exact) != count:
        return f"精确自报余力仅 {len(exact)}/{count} 场，不拼接整段变化。" if fixed else ""
    sequence = _numbers(exact)
    up = all(a <= b for a, b in pairwise(exact))
    down = all(a >= b for a, b in pairwise(exact))
    if up and down:
        return f"次数与自报余力均未见变化（余力 {sequence}）。" if fixed else ""
    if not fixed and exact[-1] >= exact[0]:
        return ""
    note = (
        ("次数持平" if fixed else f"次数 {reps[0]:g}→{reps[-1]:g}")
        + "，自报余力"
        + effort_direction(exact)
    )
    if fixed and (up or down):
        note += "，同样次数感觉" + ("更轻松" if up else "更吃力")
    if exact[-1] == exact[-2] and count > 2:
        note += f"，最近两次均为 {exact[-1]:g}"
    return note + f"（{sequence}）。"


def _distribution(scope, tables, active):
    # The first/last contrast must not erase a more informative turning point.
    candidates = [
        t
        for t in tables
        if t.get("constant")
        and t["delta"][0] > 0
        and t["delta"][-1] < 0
        and all(r["planned"] for r in t["rows"])
    ]
    if not candidates or not all("delta" in t for t in tables):
        return
    primary = next(
        (t for t in candidates if t["exercise_id"] == active["exercise_id"]), candidates[0]
    )
    runs = primary["rows"]
    first, last = runs[0]["values"], runs[-1]["values"]
    title = f"{primary['name']}首组从 {first[0]:g} 次提高到 {last[0]:g} 次，{len(first)} 组总次数没有增加"
    notes = [primary["note"]]
    primary["show_changes"] = True
    for t in tables:
        if t is primary:
            continue
        a, b = t["rows"][0]["values"], t["rows"][-1]["values"]
        if t["steady"]:
            notes.append(f"{t['name']} {len(a)} 组保持不变。")
        else:
            notes.append(f"{t['name']}首组 {a[0]:g}→{b[0]:g} 次，末组 {a[-1]:g}→{b[-1]:g} 次。")
    scope["titles"]["month"] = title
    scope["notes"]["month"] = "".join(notes)
    scope["action_refs"] = [r["refs"][-1] for r in runs[-2:]]
    scope["guide"].update(
        next=f"计划允许时，看{primary['name']}首组表现相近时第 {len(first)} 组能否回升，记录实际休息和动作执行。",
        change="原因仍待核对，不能据此判断局部肌肉增长或流失。",
    )
    scope["synthesis"] = "distribution"


def _load_run(scope, points, edges, marks):
    ordered = sorted(points, key=lambda p: instant(p["occurred_at"]))
    if any(
        not p["comparison_eligible"] or p["value"] is None or p["unit"] != "repetitions"
        for p in ordered
    ):
        return
    if any(instant(a["occurred_at"]) == instant(b["occurred_at"]) for a, b in pairwise(ordered)):
        return
    i = len(ordered) - 1
    while i and (ordered[i - 1]["id"], ordered[i]["id"]) in edges:
        i -= 1
    if not i:
        return
    left, right = ordered[i - 1], ordered[i]
    if (
        left["load"] == right["load"]
        or left["load_unit"] != right["load_unit"]
        or left["load_basis"] != right["load_basis"]
    ):
        return
    run = ordered[i:]
    values = _vectors(run)
    title = f"{right['exercise']} · {marks[right['id']]['load']} 下 {_numbers(values)} 次"
    if len(values) == 1:
        check = "作为新起点，按计划记录下次同条件实绩"
        title += "，新起点"
    elif len(set(values)) == 1:
        check = "次数持平，核对自报余力和动作执行"
        title += "，持平"
    elif values[-1] < values[-2]:
        fell = len(values) > 2 and values[-2] < values[-3]
        title += "，连续回落" if fell else "，最近回落"
        check = "核对实际休息、动作执行和当天状态"
    else:
        check = (
            "看新重量下的提高能否保持" if values[-1] > values[-2] else "看最近持平时的余力和执行"
        )
    scope["titles"]["month"] = title
    scope["notes"]["month"] = (
        f"{_date(right)} 换重，之前为{marks[left['id']]['load']}，跨重量不计算升降。"
    )
    scope["guide"].update(
        next="计划允许时，" + check + "。",
        change="只用新条件下的连续记录看变化，旧高点不作为目标。",
    )
    scope["action_refs"] = [p["id"] for p in run[-2:]]
    scope["synthesis"] = "load"


def _month(scope, facts, inventory, marks, active, permitted):
    tasks = defaultdict(list)
    edges = set()
    effort = defaultdict(list)
    for row in scope["rows"]:
        tasks[row["exercise_id"]].append(row)
        points = [inventory[ref] for ref in row["refs"]]
        fact = facts[row["series_id"]]
        if fact.get("prior_work_unknown"):
            scope["notes"]["month"] = (
                "按实记次数列出。缺组开始时刻，前序完成量待核，不能确认同条件走势。"
            )
            continue
        edges.update((p["from_ref"], p["to_ref"]) for p in fact["in_period"]["transitions"])
        if not row["breaks"] and len(fact["in_period"]["transitions"]) == len(points) - 1:
            if note := _reserve(points):
                effort[note].append(row)
    tables = scope["tables"] = [
        _set_table(rows, inventory, marks, edges) for rows in tasks.values()
    ]
    if scope.get("highlight") and active:
        target = next(t for t in tables if t["exercise_id"] == active["exercise_id"])
        if target.get("constant") and not target["steady"]:
            scope["notes"]["month"] = target["note"]
            scope["synthesis"] = "highlight"
    if scope.get("order") or scope.get("highlight") or not permitted or not active:
        return
    rows = scope["rows"]
    if (
        len(tasks) == 1
        and len(rows) > 1
        and len({r["position"] for r in rows}) == 1
        and not any(r["ambiguous"] for r in rows)
    ):
        _load_run(scope, [inventory[ref] for r in rows for ref in r["refs"]], edges, marks)
    if all(
        facts[r["series_id"]]["in_period"]["pattern"] in ("rising", "falling", "recorded_equal")
        for r in rows
    ):
        _distribution(scope, tables, active)
    for note, group in effort.items():
        if (
            len(group) == len(rows)
            and len({tuple(r["sessions"]) for r in group}) == 1
            and len(tasks) == 1
        ):
            if not scope.get("synthesis"):
                subject = group[0]["name"]
                if len(group) > 1:
                    subject += f" {len(group)} 组"
                else:
                    subject += f"第 {group[0]['position']} 组"
                scope["titles"]["month"] = subject + " · " + note.rstrip("。")
                scope["notes"]["month"] = "自报感受受动作幅度和休息影响，不能直接决定调重。"
                scope["synthesis"] = "effort"
                if len(group) == 1:
                    reps = _vectors([inventory[ref] for ref in group[0]["refs"]])
                    if len(set(reps)) > 1:
                        scope["guide"]["next"] = (
                            "按计划核对相近努力程度和执行条件下能否保持，记录实际休息。"
                        )
        else:
            for r in group:
                r["context"] = note
                table = next(t for t in tables if t["exercise_id"] == r["exercise_id"])
                if len(group) < len(rows):
                    table["note"] += f"第 {r['position']} 组" + note


def _week_title(rows, mode):
    # One latest set per slot. Never erase an equipment or side distinction.
    if len({(r["exercise_id"], r["position"]) for r in rows}) != len(rows) or any(
        not r["position"] for r in rows
    ):
        return ""
    if len({r["name"] for r in rows}) != len({r["exercise_id"] for r in rows}):
        return ""
    if (
        mode == "aligned"
        and len(rows) > 1
        and len({r["exercise_id"] for r in rows}) == 1
        and len({tuple(r["sessions"]) for r in rows}) == 1
        and all(r[mode]["sizes"] == [0, len(r["sessions"])] and not r["unconfirmed"] for r in rows)
    ):
        return f"{rows[0]['name']}的 {len(rows)} 个工作组暂无同期对照"
    deltas = [r[mode]["delta"] for r in rows]
    if any(d is None for d in deltas) or len({r["unit"] for r in rows}) != 1:
        return ""
    same_period = len({tuple(r[mode].get("sizes", ())) for r in rows}) == 1
    if not same_period or len({tuple(r["sessions"]) for r in rows}) != 1:
        return ""
    unit = rows[0]["unit"]
    more, less = ("多", "少") if mode == "last" else ("高", "低")

    def change(n):
        return "持平" if not n else (more if n > 0 else less) + f" {abs(n):g} {unit}"

    exercises = defaultdict(list)
    for r in rows:
        exercises[r["exercise_id"]].append(r)
    if not any(len(group) > 1 for group in exercises.values()):
        return ""
    if len(set(deltas)) == 1:
        subject = rows[0]["name"] if len(exercises) == 1 else f"{len(exercises)} 个动作"
        comparison = "上次" if mode == "last" else "上周同期"
        return (
            f"{subject}的 {len(rows)} 个工作组均"
            + ("比" if deltas[0] else "与")
            + comparison
            + change(deltas[0])
        )
    parts = []
    for group in exercises.values():
        changes = []
        for r in sorted(group, key=lambda r: r["position"]):
            if d := r[mode]["delta"]:
                slot = r["position"]
                label = "首组" if slot == 1 else f"第 {slot} 组"
                changes.append(label + change(d))
        if changes:
            parts.append(group[0]["name"] + "，".join(changes))
    if count := deltas.count(0):
        parts.append(f"其余 {count} 组持平")
    return "，".join(parts)


def _week(scope, inventory, active, permitted):
    rows = scope["rows"]
    for mode in ("last", "aligned"):
        ordered = sorted(
            rows, key=lambda r: (r[mode]["delta"] == 0, r[mode]["delta"] is None, r != active)
        )
        for i, r in enumerate(ordered):
            r.setdefault("order_index", {})[mode] = i
            r.setdefault("fold", {})[mode] = (
                r[mode]["delta"] == 0
                and len(rows) > 1
                and any(x[mode]["delta"] not in (0, None) for x in rows)
            )
        if title := _week_title(rows, mode):
            scope["titles"][mode] = title
    if not active:
        return
    pair = active["last"]
    same = [r for r in rows if r["exercise_id"] == active["exercise_id"]]
    same.sort(key=lambda r: r["position"] or 0)
    if all(r["last"]["delta"] is not None for r in same) and len(same) > 1:
        ends = [[inventory[r["last"]["refs"][i]] for r in same] for i in (0, 1)]
        if all(len({p["session_id"] for p in pts}) == 1 and not _exclusion(pts) for pts in ends):
            a, b = ends
            changes = [
                f"第 {p['set_position']} 组 {p['value']:g}→{q['value']:g}"
                for p, q in zip(a, b, strict=True)
                if p["value"] != q["value"]
            ]
            if len(changes) <= 2 and changes:
                left, right = sum(_vectors(a)), sum(_vectors(b))
                total = f"均为 {left:g}" if left == right else f"{left:g}→{right:g}"
                kind = (
                    ""
                    if a[0].get("planned_work_sets") and b[0].get("planned_work_sets")
                    else "已记录的"
                )
                dates = (
                    [_date(p) for p in (a[0], b[0])]
                    if a[0]["date"][:4] == b[0]["date"][:4]
                    else [a[0]["date"], b[0]["date"]]
                )
                note = (
                    f"{dates[0]} 至 {dates[1]}，{active['name']}"
                    + "、".join(changes)
                    + f" 次，{kind}{len(a)} 组合计{total} 次。"
                )
                if scope["sessions"] == 1:
                    note += "本周只记录 1 场，无周内走势。"
                scope["notes"]["last"] = note
                if (
                    permitted
                    and all(r["last"]["delta"] is not None for r in rows)
                    and len(same) >= 3
                    and any(r["last"]["delta"] > 0 for r in same)
                    and any(r["last"]["delta"] < 0 for r in same)
                ):
                    scope["synthesis"] = "split"
    if (
        pair.get("reason")
        and len(pair["refs"]) == 2
        and all(r["last"]["delta"] is None for r in rows)
        and not any(r["unconfirmed"] for r in rows)
    ):
        a, b = [inventory[ref] for ref in pair["refs"]]
        if pair.get("display_before") is not None and b["value"] is not None:
            scope["titles"]["last"] = (
                f"{active['name']}第 {active['position']} 组 · {pair['reason']}，分开看"
            )
            scope["notes"]["last"] = (
                f"{_date(a)} {pair['previous_load']} × {a['value']:g} {active['unit']}，{_date(b)} {active['load']} × {b['value']:g} {active['unit']}。"
            )
    if active["aligned"]["delta"] is not None:
        item = active["aligned"]
        a, b = item["sizes"]
        scope["notes"]["aligned"] = (
            f"{active['name']}第 {active['position']} 组 · 上周同期 {a} 场与本周 {b} 场中位数 {item['before']:g}→{item['after']:g} {active['unit']}。下一步依据最近实绩。"
        )


def _week_scope(scope, inventory, active, permitted):
    rows = scope["rows"]
    qualified = [r for r in rows if r["last"]["delta"] is not None]
    other = [r for r in rows if r["last"]["delta"] is None]
    if (
        qualified
        and other
        and active in qualified
        and all(r["last"].get("previous_load") for r in other)
    ):
        lead = active["last"]["delta"]
        if lead:
            change = ("多" if lead > 0 else "少") + f" {abs(lead):g} {active['unit']}"
            parts = [f"{active['name']}第 {active['position']} 组{change}"]
            for r in other:
                parts.append(f"{r['name']}第 {r['position']} 组" + r["last"]["reason"])
            if equal := sum(r["last"]["delta"] == 0 for r in qualified):
                parts.append(f"{equal} 组持平")
            if rest := sum(bool(r["last"]["delta"]) for r in qualified) - 1:
                parts.append(f"另有 {rest} 组变化")
            scope["titles"]["last"] = "，".join(parts)
    if (
        not permitted
        or other
        or not _week_title(rows, "last")
        or len({r["exercise_id"] for r in rows}) < 2
    ):
        return
    delta = active["last"]["delta"]
    if not delta or not all(r["last"]["delta"] == delta for r in rows):
        return
    if (
        any(r["context"] or r["unconfirmed"] for r in rows)
        or len({tuple(inventory[i]["session_id"] for i in r["last"]["refs"]) for r in rows}) != 1
    ):
        return
    a, b = [inventory[ref] for ref in active["last"]["refs"]]
    scope["notes"]["last"] = f"{_date(a)} 至 {_date(b)}，逐组对照相同条件的实绩。"
    if scope["sessions"] == 1:
        scope["notes"]["last"] += "本周只记录 1 场，无周内走势。"
    scope["guide"]["next"] = "下次有安排时，按原顺序记录实际休息和努力程度，" + (
        "看同条件下的增加能否保持。" if delta > 0 else "核对回落是否重复。"
    )
    scope["action_refs"] = scope["finding_refs"]["last"]
    scope["synthesis"] = "uniform"


def summarize(scope, facts, inventory, marks, actions, weekly, detail):
    rows = scope["rows"]
    lookup = {r["series_id"]: r for r in rows}
    active = next((lookup[a["series_id"]] for a in actions if a["series_id"] in lookup), rows[0])
    if scope.get("highlight"):
        active = lookup[scope["highlight"]["series_id"]]
    if scope.get("order"):
        active = lookup[(scope["order"].get("series_ids") or [scope["order"]["series_id"]])[0]]
    scope["notes"] = {}
    scope["action_refs"] = (
        (active["last"].get("evidence_refs") or active["last"]["refs"])
        if weekly
        else active["refs"][-2:]
    )
    falling = [r for r in rows if r["direction"] == "fall"]
    if scope.get("order"):
        scope["action_refs"] = scope["order"]["refs"]
    elif (
        len(falling) > 1
        and scope["guide"].get("next")
        and all(r["position"] == active["position"] for r in falling)
    ):
        scope["action_refs"] = [
            ref for r in falling for ref in (r["last"]["refs"] if weekly else r["refs"][-2:])
        ]
    modes = ("last", "aligned") if weekly else ("month",)
    scope["finding_refs"] = {
        m: list(
            dict.fromkeys(
                ref
                for row in rows
                for ref in (
                    row["refs"] if m == "month" else row[m].get("evidence_refs") or row[m]["refs"]
                )
            )
        )
        for m in modes
    }
    permitted = all(
        a["plan_status"] in {"selected", "not_selected"} and not a.get("stopped_refs")
        for a in actions
    )
    if weekly:
        _week(scope, inventory, active, permitted)
        if not detail and not any(a.get("prior_observation") for a in actions):
            _week_scope(scope, inventory, active, permitted)
        if detail:
            scope["followup_focus"] = detail
            scope["titles"]["last"] = detail["title"]
            scope["notes"]["last"] = detail["reason"]
            scope["action_refs"] = detail["refs"]
            scope["finding_refs"]["last"] = list(detail["refs"])
            if detail["after"] is None:
                scope["finding_refs"]["last"].extend(
                    ref for row in rows for ref in row["refs"] if row["position"] == 1
                )
            else:
                scope["finding_refs"]["last"].extend(
                    ref
                    for row in rows
                    if row["position"] and row["position"] < detail["position"]
                    for ref in row["last"]["refs"]
                    if inventory[ref]["session_id"]
                    in {inventory[i]["session_id"] for i in detail["refs"]}
                )
            if permitted:
                scope["guide"].update(next=detail["action"])
            scope["synthesis"] = "followup"
    else:
        _month(scope, facts, inventory, marks, active, permitted)
        if (
            not scope["notes"]
            and len(falling) > 1
            and all(len(r["peaks"]) == 1 and not r["breaks"] for r in falling)
        ):
            ref = falling[0]
            aligned = ref["aligned"]
            trace = [(_date(inventory[i]), inventory[i]["value"]) for i in ref["refs"]]
            if aligned["delta"] is not None and all(
                r["sessions"] == ref["sessions"]
                and r["unit"] == ref["unit"]
                and [(_date(inventory[i]), inventory[i]["value"]) for i in r["refs"]] == trace
                and r["aligned"]["delta"] == aligned["delta"]
                and r["aligned"]["sizes"] == aligned["sizes"]
                for r in falling
            ):
                peak = inventory[ref["peaks"][0]]
                scope["notes"]["month"] = (
                    f"回落的 {len(falling)} 项均在 {_date(peak)} 达到 {peak['value']:g} {ref['unit']}，"
                    f"{trace[-1][0]} 为 {trace[-1][1]:g} {ref['unit']}。全月中位数 {aligned['after']:g} {ref['unit']}，"
                    f"较此前 {aligned['sizes'][0]} 场 {aligned['delta']:+g} {ref['unit']}。"
                )


def bind_summary(scope, brief, claims, references):
    """Bind the same signed choice to navigation, downloadable text and the next issue."""
    weekly = references is not None
    mode = "last" if weekly else "month"
    kind = scope.get("synthesis")
    if not kind:
        # A common action can refer to several equally important work positions.
        # Use its own signed series, preserving a dedicated order or highlight trace.
        if not (scope.get("order") or scope.get("highlight") or scope["guide"].get("next")):
            action_ids = set(
                references["action"]
                if weekly
                else (
                    sid
                    for claim in claims
                    if claim["role"] == "action"
                    for sid in claim["series_ids"]
                )
            )
            subjects = [r for r in scope["rows"] if r["series_id"] in action_ids]
            if len(subjects) > 1 and not weekly:
                scope["action_refs"] = [ref for r in subjects for ref in r["refs"][-2:]]
        return
    detail = scope.get("followup_focus")
    ids = [r["series_id"] for r in scope["rows"] if set(r["refs"]) & set(scope["action_refs"])]
    if detail:
        ids = [detail["series_id"]]
    guide = scope["guide"]
    finding = scope["titles"][mode].rstrip("。") + "。" + scope["notes"].get(mode, "")
    if kind == "highlight":
        finding = brief["finding"] + scope["notes"]["month"]
    if kind == "load":
        finding += brief["finding"]
    if kind == "split":
        guide["sleep"] = brief["body"]
    if kind == "effort":
        finding += brief["finding"]
    if kind == "distribution":
        finding = scope["label"] + "｜组位分化。" + finding
    if detail:
        if not references["body"]:
            brief["body"] = "缺少可比的练前身体配对，不能据此判断恢复。"
        if detail["after"] is None:
            brief["update"] = "未记录的组仍待观察，不按零次计算。"
        elif detail["status"] == "observed_under_changed_conditions":
            brief["update"] = "两次记录分开看，同条件判断待核实。"
        if any(r["exercise_id"] != detail["exercise_id"] for r in scope["rows"]):
            finding += brief["finding"]
    for role, text in (("finding", finding), ("action", guide.get("next"))):
        if not text:
            continue
        series = ids if role == "action" or detail else [r["series_id"] for r in scope["rows"]]
        brief[role] = text
        claims[:] = [c for c in claims if c["role"] != role]
        claims.append(dict(role=role, text=text, series_ids=series))
        if weekly:
            references[role] = series
    if guide.get("change"):
        brief["update"] = guide["change"]
