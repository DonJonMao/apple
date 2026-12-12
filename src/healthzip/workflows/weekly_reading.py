"""Reader projection of signed week comparisons. No training scores or prescribing."""
from collections import defaultdict
from datetime import date, timedelta
from zoneinfo import ZoneInfo

from healthzip.analytics.report_observations import load_label
from healthzip.science.contracts import instant

from .observation_prose import _duration, _names, current_points
from .report_reading import outcome_unit_label


def week_label(window, sessions, last):
    start = date.fromisoformat(window["start"][:10])
    end = start + timedelta(days=6)
    observed = instant(window["observed_end"]).astimezone(ZoneInfo(window["timezone"]))
    progress = "完整周" if window["complete"] else "截至周" + "一二三四五六日"[observed.weekday()] + f"{observed:%H:%M}"
    span = f"{start} 至 " + (f"{end:%m-%d}" if start.year == end.year else str(end))
    return f"{span} · {progress} · 已记 {sessions} 场" + (" · 最近 " + last[5:] if last else "")


def priority(fact):
    week = fact["week"]
    movement = week["direction"]
    changed = week["barrier"] in ("order", "conditions", "prior_work")
    last = fact["points"][-1]
    return (not week["latest_variant"], not (changed and movement != "level"),
            movement != "fall", not changed, not movement, movement == "level",
            (last.get("attribution") or {}).get("priority") != 1, not fact.get("planned"),
            not last.get("is_reference"),
            last.get("exercise_position") or 0, fact["set_position"] or 0, instant(last["occurred_at"]))


def _when(points):
    months = {p["date"][:7] for p in points}
    years = {p["date"][:4] for p in points}

    def label(p):
        day = p["date"]
        when = day if len(years) > 1 else day[5:] if len(months) > 1 else f"{int(day[-2:])} 日"
        return when + (" " + p["local_time"] if sum(q["date"] == day for q in points) > 1 else "")

    return label


def _change(group, records, *, show_dates=True):
    f = group[0]
    w = f["week"]
    pair = w["pair"]
    last = f["points"][-1]
    unit = outcome_unit_label(f["unit"])
    name = _names(group)
    if not pair:
        if not f["in_period"]["latest_ref"] or "ambiguous_time" in last["limitations"]:
            return name + "同刻有多条实绩，先后不明"
        value = f"{last['value']:g} {unit}" if last["value"] is not None else "实际值缺失"
        if w["barrier"] or not last.get("comparison_eligible"):
            why = {"conditions": "器械、负荷或执行条件已变", "order": "顺序已变",
                   "prior_work": "前序工作组已变"}.get(w["barrier"], "原组或先后顺序受限")
            before = records.get(w["stopped_ref"])
            previous = ""
            if before:
                when = _when([before, last])
                previous = f"{when(before)}至{when(last)}，"
                if w["barrier"] == "conditions":
                    old, new = (load_label(p["load"], p["load_unit"], p["load_basis"]) for p in (before, last))
                    if old != new:
                        previous += old + "→" + new + "，"
            return f"{name}{previous}{why}，本次{value}，不跨条件判升降"
        return f"{name} {value}，先作起点"
    left, right = (records[pair[key]] for key in ("from_ref", "to_ref"))
    when = _when([left, right])
    span = f"{when(left)}到 {when(right)}，" if show_dates else ""
    change = pair["delta"]
    reference = "本周末次" if pair["within_week"] else "比上次"
    if change == 0:
        return f"{name} {span}持平（{pair['after']:g} {unit}）"
    verb = "多" if change > 0 else "少"
    if pair["within_week"]:
        reference = "本周末次回落，较上次" if change < 0 else "本周末次增加，较上次"
    each = "各" if len(group) > 1 else ""
    return (f"{name} {span}{pair['before']:g}→{pair['after']:g} {unit}，"
            f"{reference}{each}{verb} {abs(change):g} {unit}")


def _order(fact, records):
    w = fact["week"]
    earlier = records.get(w["stopped_ref"])
    after = records[w["connected_refs"][0]]
    if not earlier or w["barrier"] not in ("order", "prior_work"):
        return ""
    when = _when([earlier, after])
    if w["barrier"] == "prior_work":
        return f"{when(after)}起前序工作组数改变，分开对照。"
    a, b = earlier["exercise_position"], after["exercise_position"]
    original = {p["exercise_id"] for p in records.values() if p["session_id"] == earlier["session_id"]
                and a is not None and p["exercise_position"] is not None and p["exercise_position"] > a}
    crossed = [p["exercise"] for p in records.values() if p["session_id"] == after["session_id"]
               and a is not None and b is not None and p["exercise_position"] is not None
               and p["exercise_id"] in original and a <= p["exercise_position"] < b]
    move = "移到" + "、".join(dict.fromkeys(crossed)) + "之后" if crossed else "顺序改变"
    unit = outcome_unit_label(fact["unit"])
    value = f" {earlier['value']:g} {unit}" if earlier.get("value") is not None else ""
    return (f"{fact['exercise']} {when(after)}起{move}。"
            f"{when(earlier)}原顺序{value}另看。")


def target_week(facts, records):
    groups = defaultdict(list)
    for f in facts:
        w = f["week"]
        if not w["latest_variant"]:
            continue
        pair = w["pair"]
        key = (tuple(pair[k] for k in ("from_date", "to_date", "before", "after")),
               records[pair["from_ref"]]["session_id"], records[pair["to_ref"]]["session_id"],
               f["set_position"], f["unit"], w["barrier"]) if pair else (f["series_id"],)
        groups[key].append(f)
    directions = {group[0]["week"]["direction"] for group in groups.values()}
    primary = facts[0]
    w = primary["week"]
    lead = _order(primary, records)
    priority_kind = "order" if lead else "conditions" if w["barrier"] == "conditions" else ""
    if not lead and {"rise", "fall"} <= directions:
        lead = "动作方向分化。" if len({f["exercise_id"] for f in facts}) > 1 else "不同组位方向分化。"
        priority_kind = "divergent"
    pairs = [group[0]["week"]["pair"] for group in groups.values()]
    same_visits = bool(pairs and all(pairs) and len({
        (records[p["from_ref"]]["session_id"], records[p["to_ref"]]["session_id"],
         p["from_date"], p["to_date"]) for p in pairs}) == 1 and pairs[0]["from_date"] != pairs[0]["to_date"])
    if same_visits:
        left, right = (records[pairs[0][key]] for key in ("from_ref", "to_ref"))
        when = _when([left, right])
        lead += f"{when(left)}到 {when(right)}，"
    lines = [_change(group, records, show_dates=not same_visits) for group in groups.values()]
    text = lead + "。".join(lines) + "。"
    if len(w["current"]["refs"]) >= 2 and w["delta"] and w["delta"] > 0 and w["direction"] == "fall":
        matched = [f for f in facts if f["week"]["direction"] == "fall" and (f["week"]["delta"] or 0) > 0]
        text += _names(matched) + "本周中位数较上周同期高。"
    return text, priority_kind


def week_refs(f):
    w = f["week"]
    pair = w["pair"] or {}
    selected = [p["id"] for p in current_points(f)] + w["previous_progress"]["refs"]
    selected += [pair.get("from_ref"), w["stopped_ref"]]
    selected += [r["from_ref"] for r in w["recent"]]
    return list(dict.fromkeys(ref for ref in selected if ref))


def week_details(f, records):
    w = f["week"]
    unit = outcome_unit_label(f["unit"])
    load = load_label(f["load"], f.get("load_unit"), f.get("load_basis"))
    lines = [f"{f['display_exercise']} · {load} · 原第 {f['set_position']} 组。"]
    points = current_points(f)
    when = _when(points)
    sequence = "、".join(when(p) + (f" {p['value']:g} {unit}" if p.get("value") is not None else " 未填") for p in points)
    lines.append("周内记录 " + sequence + "。")
    if len(points) == 1:
        lines.append("周内只有一场，尚无周内走势。")
    elif f["in_period"]["excluded_transitions"]:
        lines.append("执行条件或先后次序受限，不能连成一条走势。")
    elif f["in_period"]["pattern"] == "fluctuating":
        lines.append("周内有升有降。")
    if w["latest_variant"]:
        lines.append(_order(f, records) + _change([f], records) + "。")
        if len(w["recent"]) > 1 and w["direction"] in ("rise", "fall"):
            run = w["recent"]
            verb = "回落" if w["direction"] == "fall" else "增加"
            lines.append(f"自 {run[0]['from_date']} 起，记录连续 {len(run)} 次{verb}。")
    for label, x in (("本周", w["current"]), ("上周同期", w["previous_progress"])):
        value = f"中位数 {x['median']:g} {unit}" if x["median"] is not None else "没有可比值"
        lines.append(f"{label} [{x['start']}, {x['end']})，{x['sessions']} 场可比，{value}。")
    if w["delta"] is not None:
        lines.append(f"同期中位数相差 {abs(w['delta']):g} {unit}。")
    elif w["previous_progress"]["observed_sessions"]:
        lines.append("同期条件或组位不连续，不能直接比较两个中位数。")
    return "".join(lines)


def _body(facts):
    lines = {}
    priorities = set()
    for f in facts:
        body = f["week"]["body"]
        for item in [body["sleep"], *body["physiology"]]:
            if not item["pairs"]:
                continue
            pair = item["pairs"][0]
            left, right = pair["body_before"], pair["body_after"]
            metric = item.get("metric", "main_sleep_minutes")
            if metric == "main_sleep_minutes":
                text = "主睡眠" + ("均为 " + _duration(left) if left == right else f"{_duration(left)}→{_duration(right)}")
                if item["support"]:
                    text += "，睡得更短与记录减少同时出现，不能确定原因"
                    priorities.add("sleep")
                elif left <= right and item["counterexamples"]:
                    text += "，这次没有睡得更短"
                elif item["counterexamples"]:
                    text += "，睡得更短时实绩没有减少"
            elif metric == "resting_heart_rate_bpm":
                text = f"练前静息心率 {left:g}→{right:g} bpm"
                if item["support"]:
                    text += "，与回落同时出现，不能确定原因"
                    priorities.add("heart_rate")
                elif item["counterexamples"]:
                    text += "，回落时心率未升高" if right <= left else "，心率升高时实绩没有减少"
            elif metric == "hrv_sdnn_ms":
                text = f"练前 SDNN {left:g}→{right:g} ms，不据此判断恢复"
            else:
                continue
            lines.setdefault((pair["from_date"], pair["to_date"], text), []).append(f)
    if not lines:
        late = any(p.get("late_body") for f in facts for p in current_points(f))
        return "missing", ("有记录在训练后才到达。" if late else "") + "缺少可比的练前身体配对，不能据此判断恢复。"
    reading = []
    for (start, end, text), matched in lines.items():
        prefix = "" if len(matched) == len(facts) else _names(matched) + "的"
        reading.append(f"{prefix}{start[5:] if start[:4] == end[:4] else start} 和 {end[5:] if start[:4] == end[:4] else end}，{text}。")
    return ("combined" if len(priorities) > 1 else next(iter(priorities), "execution")), "".join(reading)


def week_brief(targets, actions, overall, facts, training, historical, body_overview):
    safety = "状态如常、无相关不适且热身正常时再对照。有不适或明显疲劳先处理状态，不为复测硬做。"
    if not targets:
        recorded = bool(training.get("completed_work_sets"))
        finding = "本周已有工作组，部位归属待核对。" if recorded else "本周尚无工作组实绩。"
        if historical and not recorded:
            prior = [a["exercise"] for a in actions if a.get("prior_observation")]
            finding += "上次关注 · " + "、".join(dict.fromkeys(prior or historical)) + "仍待观察。"
        return "start", {"finding": finding, "body": body_overview or "身体记录不足，不能推断今天的状态。",
                         "action": "下次有安排时，记录器械、负荷和实际完成量。未安排不加练。",
                         "safety": safety, "update": "同条件下再有实绩，才可核对变化。"}
    primary = targets[0]
    active = [facts[s] for s in primary["series_ids"] if facts[s]["week"]["latest_variant"]]
    lead = active[0]
    falling = [f for f in active if f["week"]["direction"] == "fall"]
    relevant = falling or [lead]
    finding = "\n".join(dict.fromkeys(t["headline"] for t in targets))
    if primary["priority"] in ("conditions", "order"):
        relevant = [lead]
    focus, body = _body(relevant)
    if len(targets) > 1 and focus != "missing" and not overall.get("pairs"):
        body = primary["label"] + "相关训练前，" + body
    update = ("同条件回升会削弱继续回落的判断。" + ("只有一项回升就分开看。" if len(falling) > 1 else "")
              if falling else "下次按相同条件记录，再看各项能否保持。")
    focus = primary["priority"] or focus
    if focus == "order":
        relevant = [lead]
        task = "先核对顺序和前序负担，按相同顺序分开观察"
        update = "恢复原顺序后若回升，再核对前序负担。一次变化不能确定原因。"
    elif focus == "conditions" or (not lead["week"]["pair"] and lead["week"]["barrier"]):
        relevant = [lead]
        task = "先确认器械、负荷、顺序与原组质量，按新条件单独记录"
        update = "条件一致后再核对变化，旧成绩不作新目标。"
    elif overall.get("pairs"):
        focus = "overall"
        shared = overall["pairs"][-1]
        relevant = [facts[p["series_id"]] for p in shared["supports"]]
        task = "先核对当天感受、热身和整体安排，再分别观察"
        update = "若只有一项回升，分开核对，不能据此确定共同原因。"
    elif focus == "divergent":
        task = "先核对下降项的实际休息、执行和前序负担"
    elif not lead["week"]["pair"]:
        focus = "start"
        task = "先确认器械、负荷与组位，再记录实际完成量"
    elif focus == "heart_rate":
        task = "先核对练前感受、热身和近期安排，记录静息心率"
        update = "若心率接近平常而仍回落，心率解释会减弱。"
    elif focus == "sleep":
        task = "先核对睡眠与练前感受，再看同条件实绩"
        update = "若睡眠接近平常而仍回落，睡眠解释会减弱。"
    elif focus == "combined":
        task = "先看练前感受与热身，分别核对睡眠和静息心率"
    elif focus == "missing":
        task = "先记一项练前疲劳感受，再核对实际休息和执行"
    else:
        task = "先核对实际休息、动作执行和练前疲劳"
    statuses = {a["plan_status"] for a in actions if a["series_id"] in {f["series_id"] for f in relevant}}
    prefix = "今天的计划中，" if "selected" in statuses else "下次有安排时，"
    action = prefix + "针对" + _names(relevant) + "，" + task + "。"
    if "conditions_changed" in statuses:
        action = "今天的计划条件已改，先核对" + _names(relevant) + "的新条件，分开记录。"
    elif statuses & {"not_scheduled", "group_not_scheduled"}:
        action = "今天未安排的组不加练。" + _names(relevant) + "下次有安排时，" + task + "。"
    elif "ambiguous_instances" in statuses:
        action = "计划中有重复动作，先确认实例和组位。" + action
    return focus, dict(finding=finding, body=body, action=action, safety=safety, update=update)
