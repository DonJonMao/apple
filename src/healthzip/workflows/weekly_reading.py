"""Reader projection of signed week comparisons. No training scores or prescribing."""
from collections import defaultdict
from datetime import date, timedelta
from zoneinfo import ZoneInfo

from healthzip.analytics.report_observations import (
    direct_rir_series,
    effort_direction,
    has_joint_decline,
    load_label,
)
from healthzip.science.contracts import instant

from .observation_execution import next_check
from .observation_handoff import handoff
from .observation_prose import _duration, _names, crossed_names, current_points, preceding_work
from .report_reading import outcome_unit_label


def week_label(window, sessions, last):
    start = date.fromisoformat(window["start"][:10])
    end = start + timedelta(days=6)
    observed = instant(window["observed_end"]).astimezone(ZoneInfo(window["timezone"]))
    progress = "完整周" if window["complete"] else "截至周" + "一二三四五六日"[observed.weekday()] + f"{observed:%H:%M}"
    span = f"{start} 至 " + (f"{end:%m-%d}" if start.year == end.year else str(end))
    return f"{span} · {progress} · 已记 {sessions} 场" + (" · 最近 " + last[5:] if last else "")


def bind_level_readings(facts, records):
    """Project equal endings from the qualified run, never from a loose lookback.

    Facts here are the reader's private copies. Keep the compact two-point
    wording on an unchanged secondary task, but retain any earlier change or
    movement of directly reported reserve in the signed comparison.
    """
    active = [f for f in facts if f["week"]["latest_variant"]]
    all_level = all(f["week"]["direction"] == "level" for f in active)
    for fact in active:
        w = fact["week"]
        if w["direction"] != "level":
            continue
        refs = w["connected_refs"]
        count = len(w["recent"]) + 1
        # Include the single transition into the level run when available.
        before = records[refs[-count - 1]] if len(refs) > count else None
        change = w["pair"]["after"] - before["value"] if before else None
        reserve = ()
        if fact["unit"] == "repetitions":
            values = direct_rir_series([records[r] for r in refs[-min(3, count):]])
            if len(set(values)) > 1:
                reserve = values
        if all_level or change or reserve:
            fact["level"] = {"refs": refs[-count:], "before": before, "change": change, "reserve": reserve}


def _level_question(f):
    level = f.get("level") or {}
    if (level.get("change") or 0) < 0:
        return "below"
    if level.get("reserve"):
        return "reserve"
    return "above" if level.get("change") else ""


def priority(fact):
    week = fact["week"]
    movement = week["direction"]
    changed = week["barrier"] in ("order", "conditions", "prior_work")
    last = fact["points"][-1]
    question = _level_question(fact)
    return (not week["latest_variant"], not (changed and movement != "level"),
            movement != "fall", not changed, not movement, movement == "level",
            question != "below", question != "reserve", not question,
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


def _reference_date(point, w, when):
    label = when(point)
    if w["previous_progress"]["start"][:10] <= point["date"] < w["current"]["start"][:10]:
        return "上周 " + label
    return label


def _level_reading(f, records):
    level = f.get("level")
    unit = outcome_unit_label(f["unit"])
    value = f"{f['week']['pair']['after']:g} {unit}"
    if not level:
        return f"持平（{value}）"
    text = f"最近 {len(level['refs'])} 场均为 {value}"
    if before := level["before"]:
        when = _when([before, *(records[r] for r in level["refs"])])
        earlier = _reference_date(before, f["week"], when)
        comparison = "低于" if level["change"] < 0 else "高于"
        text += f"，{comparison}{earlier}的 {before['value']:g} {unit}"
    if values := level["reserve"]:
        which = "最近 3 场" if len(level["refs"]) > len(values) else ""
        text += "，" + which + "自报余力 " + "→".join(f"{v:g}" for v in values) + " 次，" + effort_direction(values)
    return text


def _course(f, records, *, compact=False, shared=False):
    """Explain the *verified* trailing run, independently of period medians."""
    w, segment = f["week"], f["in_period"]
    run, pair = w["recent"], w["pair"]
    direction, prior = w["direction"], w.get("preceding")
    if f.get("descriptive_only") or not run or direction not in {"rise", "fall"}:
        return ""
    unit = outcome_unit_label(f["unit"])
    high = records.get(w.get("high_ref"))
    points = {r: records[r] for r in (pair["from_ref"], pair["to_ref"], run[0]["from_ref"],
                                     prior and prior["from_ref"], w.get("high_ref")) if r}
    when = _when(list(points.values()))

    def date_label(point):
        return _reference_date(point, w, when)

    parts = []
    if segment["pattern"] == "fluctuating":
        moves = [x["direction"] for x in segment["runs"] if x["direction"] != "level"]
        if moves == ["rise", "fall"]:
            parts.append("周内先升后降")
        elif moves == ["fall", "rise"]:
            parts.append("周内先降后升")
        else:
            parts.append("周内有升有降")
    if len(run) > 1:
        start = records[run[0]["from_ref"]]
        span = "周内" if start["phase"] == "in_period" else "跨周"
        verb = "回落" if direction == "fall" else "增加"
        peak = "高点" if high and high["id"] == start["id"] else ""
        initial = "" if shared else f" {start['value']:g} {unit}"
        start_label = f"从{date_label(start)}{peak}{initial}起"
        if compact and not peak:
            start_label = ""
        if pair["from_date"] < w["previous_progress"]["start"][:10]:
            # The sessions are adjacent in this verified run. They need not
            # occupy adjacent calendar weeks.
            parts.append(f"近 {len(run)+1} 场可比实绩连续 {len(run)} 次{verb}，上周无同组记录")
        else:
            parts.append(f"{start_label}{span}连续 {len(run)} 次{verb}")
    elif direction == "fall":
        if prior and prior["before"] == pair["after"]:
            parts.append(f"回到{date_label(records[prior['from_ref']])}水平")
        if high and high["id"] == pair["from_ref"] and high["phase"] != "in_period" and prior:
            parts.append(f"高点在{date_label(high)}")
        parts.append("暂见一次下降")
    elif prior and prior["delta"] < 0:
        parts.append("末次回升")
    if direction == "rise" and high:
        parts.append(f"未回到{date_label(high)}高点 {high['value']:g} {unit}")
    return "，".join(parts)


def _restriction(point):
    limits = set(point.get("limitations") or ())
    if "pain_or_quality_restriction" in limits:
        return "有不适或动作质量限制"
    if "repeated_session_instance" in limits:
        return "同场有重复动作，先核对实例"
    fields = [label for key, label in (
        ("equipment_instance_id", "器械"), ("side", "侧别"), ("load_basis", "负荷口径"),
        ("rom_protocol", "幅度"), ("repetition_semantics", "计次方式"),
        ("mechanically_relevant_settings", "器械设置")) if "daily_missing_" + key in limits]
    if fields:
        return "待确认" + "、".join(fields[:3]) + ("等条件" if len(fields) > 3 else "")
    return ""


def _execution_barrier(w, before, after):
    order = w["barrier"] == "order"
    field = "exercise_position" if order else "prior_completed_work_sets"
    name = "顺序" if order else "此前完成的工作组数"
    return name + ("待确认" if None in (before.get(field), after.get(field)) else "已变")


def _change(group, records, *, show_dates=True, show_task=False, compact=False, order=""):
    f = group[0]
    w, name = f["week"], _names(group)
    pair = w["pair"]
    last = f["points"][-1]
    unit = outcome_unit_label(f["unit"])
    load = load_label(f["load"], f.get("load_unit"), f.get("load_basis"))
    qualifiers = []
    if len(group) > 1 and pair and pair["delta"]:
        # A shared change has one work position, but loads can have
        # entirely different bases. Place each value beside its own lift.
        def labeled(item):
            title = _names([item])
            weight = load_label(item["load"], item["load_unit"], item["load_basis"])
            return title if weight in title else f"{title}（{weight}）"

        name = "、".join(labeled(item) for item in group)
        if f["set_position"]:
            qualifiers.append(f"均为第 {f['set_position']} 组")
    if show_task and f["set_position"] and f"第 {f['set_position']} 组" not in name:
        qualifiers.append(f"第 {f['set_position']} 组")
    if show_task and load not in name and (pair or w["barrier"] != "conditions" or _restriction(last)):
        qualifiers.append(load)
    task = "（" + "，".join(qualifiers) + "）" if qualifiers else ""
    if order and not f.get("level"):
        name += " " + order + "，"
    if not pair:
        if not f["in_period"]["latest_ref"] or "ambiguous_time" in last["limitations"]:
            date = last["date"][5:].replace("-", "/")
            return f"{name}{task} {date} 同刻有多条实绩，先后不明"
        value = f"{last['value']:g} {unit}" if last["value"] is not None else "实际值缺失"
        reason = _restriction(last)
        safety = {"pain_or_quality_restriction", "repeated_session_instance"}
        if reason and (not f.get("unconfirmed") or safety.intersection(last["limitations"])):
            return f"{name}{task}实记 {value}，{reason}，不判升降"
        from .report_attempts import actual_label

        if f.get("unconfirmed"):
            previous = records.get(w["stopped_ref"])
            shown = ""
            if (previous and not last.get("previous_uncertain")
                    and previous["exercise_id"] == last["exercise_id"]
                    and previous["set_position"] == last["set_position"]
                    and "repeated_session_instance" not in previous["limitations"]):
                shown = (previous["date"][5:].replace("-", "/") + " 上次实记 "
                         + load_label(previous["load"], previous["load_unit"], previous["load_basis"])
                         + " " + actual_label(previous) + "，")
            return (f"{name}{task}，{shown}" + last["date"][5:].replace("-", "/") + " 本次实记 " + value
                    + "，待确认" + "、".join(f["unconfirmed"]) + "，暂不比较")
        if w["barrier"] or not last.get("comparison_eligible"):
            why = {"conditions": "器械、负荷或执行条件已变",
                   "interrupted": "中间记录无法对照"}.get(w["barrier"], "原组或先后顺序受限")
            before = records.get(w["stopped_ref"])
            previous = ""
            if before:
                when = _when([before, last])
                previous = f"{when(before)}至 {when(last)}，" if show_dates else ""
                if w["barrier"] == "conditions":
                    old = load_label(before["load"], before["load_unit"], before["load_basis"])
                    if old != load:
                        why = old + "→" + load
                elif w["barrier"] in ("order", "prior_work"):
                    why = _execution_barrier(w, before, last)
                    if w.get("prior_work_unknown"):
                        missing = ("两次均" if before.get("prior_completed_work_sets") is None
                                   and last.get("prior_completed_work_sets") is None else
                                   "上次" if before.get("prior_completed_work_sets") is None else "本次")
                        recorded = f"上次 {actual_label(before)}，" if len(group) == 1 else ""
                        why = f"{recorded}{missing}缺组开始时刻，{why}"
                elif _restriction(before):
                    why = "上次" + _restriction(before)
            return f"{name}{task} {previous}{why}，本次 {value}另看"
        return f"{name}{task} {value}，先作起点"
    left, right = (records[pair[key]] for key in ("from_ref", "to_ref"))
    when = _when([left, right])
    span = f"{when(left)}到 {when(right)}，" if show_dates else ""
    change = pair["delta"]
    if change == 0:
        if f.get("level"):
            if show_dates:
                left = records[f["level"]["refs"][0]]
                when = _when([left, right])
                span = f"{when(left)}到 {when(right)}，"
            if not task and f["set_position"] and f"第 {f['set_position']} 组" not in name:
                task = "（" + ("均为" if len(group) > 1 else "") + f"第 {f['set_position']} 组）"
            if order:
                span = order + "，" + span
            return f"{name}{task}，{span}" + _level_reading(f, records)
        return f"{name}{span}" + _level_reading(f, records) + task
    verb = "多" if change > 0 else "少"
    each = "各" if len(group) > 1 else ""
    text = (f"{name} {span}{pair['before']:g}→{pair['after']:g} {unit}{task}，"
            f"比上次{each}{verb} {abs(change):g} {unit}")
    if w["barrier"] == "conditions":
        text += "，只看换条件后的记录"
    if course := _course(f, records, compact=compact):
        text += "，" + course
    return text


def _order(fact, records):
    w = fact["week"]
    earlier = records.get(w["stopped_ref"])
    after = records[w["connected_refs"][0]]
    if not earlier or w["barrier"] not in ("order", "prior_work"):
        return ""
    when = _when([earlier, after])
    if w["barrier"] == "prior_work" or None in (earlier["exercise_position"], after["exercise_position"]):
        if not w["pair"]:
            return ""
        return f"{when(after)}起{_execution_barrier(w, earlier, after)}，分开对照"
    a, b = earlier["exercise_position"], after["exercise_position"]
    positions = defaultdict(lambda: defaultdict(set))
    for p in records.values():
        positions[p["session_id"]][p["exercise"]].add(p.get("exercise_position"))
    crossed = crossed_names(fact["exercise"], positions[earlier["session_id"]], positions[after["session_id"]], a, b)
    direction = "之后" if a < b else "之前"
    move = "移到" + "、".join(crossed) + direction if crossed else f"从第 {a + 1} 项移到第 {b + 1} 项"
    return f"{when(after)}起{move}"


def _original_position(fact, records):
    w = fact["week"]
    before = records.get(w["stopped_ref"])
    if (w["barrier"] != "order" or not before or before.get("exercise_position") is None
            or records[w["connected_refs"][0]].get("exercise_position") is None):
        return ""
    when = _when([before, records[w["connected_refs"][0]]])
    unit = outcome_unit_label(fact["unit"])
    return f"{when(before)}原位置 {before['value']:g} {unit}另看。"


def _group_key(f, records):
    """The last two equal numbers can conceal opposite preceding runs."""
    w = f["week"]
    if not w["pair"] or f.get("descriptive_only"):
        return (f["series_id"],)
    refs = [w["pair"]["from_ref"], w["pair"]["to_ref"]]
    level = f.get("level")
    if level:
        refs = list(level["refs"])
        if level["before"]:
            refs.insert(0, level["before"]["id"])
        if len({records[r]["date"] for r in refs}) < len(refs):
            return (f["series_id"],)
    elif w["direction"] != "level":
        refs.extend(p["from_ref"] for p in w["recent"][:-1])
        if w.get("preceding"):
            refs.append(w["preceding"]["from_ref"])
        if w.get("high_ref"):
            refs.append(w["high_ref"])
    if w["pair"]["from_date"] == w["pair"]["to_date"]:
        # Different lifts in the same two sessions have different local
        # timestamps. A shared clock label would be false for the other lift.
        return (f["series_id"],)
    return (tuple((records[r]["session_id"], records[r]["date"], records[r]["value"]) for r in refs),
            level and level["reserve"], f["set_position"], f["unit"], w["barrier"], w["delta"], f["in_period"]["pattern"],
            tuple((p["direction"], p["length"]) for p in f["in_period"]["runs"]))


def _one_exercise(facts):
    """A common label requires the very same instance, conditions and load."""
    if len(facts) < 2 or len({f["set_position"] for f in facts}) != len(facts):
        return False
    first = facts[0]["points"][-1]
    fields = ("session_exercise_id", "exercise_id", "condition", "load", "load_basis", "load_unit", "unit")
    return bool(first.get("session_exercise_id")) and all(
        f["set_position"] and all(f["points"][-1].get(k) == first.get(k) for k in fields) for f in facts)


def _work_positions(active, records, claims):
    """Share the load and run label without pooling any work-set values."""
    first = active[0]
    load = load_label(first["load"], first["load_unit"], first["load_basis"])
    unit = outcome_unit_label(first["unit"])
    parts = []

    def add(text, facts):
        if claims is not None:
            claims.append({"role": "finding", "text": text, "series_ids": [f["series_id"] for f in facts]})
        parts.append(text)

    add(f"{first['exercise']} {load}。", active)
    groups = defaultdict(list)
    for f in active:
        w = f["week"]
        run = w["recent"]
        start = records[run[0]["from_ref"]]
        if (not f.get("descriptive_only") and len(run) > 1 and f["in_period"]["pattern"] != "fluctuating"
                and w["direction"] != "level" and w.get("high_ref") in (None, start["id"])):
            key = (w["direction"], len(run), start["session_id"], start["date"], bool(w.get("high_ref")))
        else:
            key = (f["series_id"],)
        groups[key].append(f)
    for group in groups.values():
        for i, f in enumerate(group):
            pair = f["week"]["pair"]
            movement = (_level_reading(f, records) if not pair["delta"]
                        else f"{pair['before']:g}→{pair['after']:g} {unit}")
            add(("，" if i else "") + f"第 {f['set_position']} 组 {movement}", [f])
        course = _course(group[0], records, compact=True, shared=len(group) > 1)
        if course:
            add(("，均" if len(group) > 1 else "，") + course, group)
        parts.append("。")
    return "".join(parts)


def target_week(facts, records, *, claims=None):
    active = [f for f in facts if f["week"]["latest_variant"]]
    groups = defaultdict(list)
    for f in active:
        groups[_group_key(f, records)].append(f)
    directions = {f["week"]["direction"] for f in active}
    primary = active[0]
    w = primary["week"]
    order = _order(primary, records)
    lead = ""
    priority_kind = {"order": "order", "prior_work": "order",
                     "conditions": "conditions"}.get(w["barrier"], "")
    if not order and {"rise", "fall"} <= directions:
        changing = {f["exercise_id"] for f in active if f["week"]["direction"] in {"rise", "fall"}}
        lead = "动作方向分化。" if len(changing) > 1 else "不同组位方向分化。"
        priority_kind = priority_kind or "divergent"
    sessions = {p["session_id"] for f in facts for p in current_points(f)}
    if len(sessions) == 1:
        lead = "本周 1 场，无周内走势。" + lead
    visits = []
    for f in active:
        wk = f["week"]
        pair = wk["pair"]
        start = pair["from_ref"] if pair else wk["stopped_ref"]
        if f.get("level"):
            start = f["level"]["refs"][0]
        if start:
            visits.append((records[start], f["points"][-1]))
    same_visits = len(visits) == len(active) and len({
        (a["session_id"], b["session_id"], a["date"], b["date"]) for a, b in visits
    }) == 1 and visits[0][0]["date"] != visits[0][1]["date"]
    if same_visits:
        left, right = visits[0]
        when = _when([left, right])
        lead += f"{when(left)}到 {when(right)}，"
    if claims is not None and lead:
        claims.append({"role": "finding", "text": lead, "series_ids": [f["series_id"] for f in active]})
    if same_visits and _one_exercise(active) and all(
            f["week"]["pair"] and not f["week"]["barrier"] for f in active):
        return lead + _work_positions(active, records, claims), priority_kind
    compact = (priority_kind in ("order", "conditions", "divergent")
               or sum(group[0]["week"]["direction"] in {"rise", "fall"} for group in groups.values()) > 1
               or any(p["phase"] == "in_period" and p["session_id"] not in sessions for p in records.values()))
    lines = []
    for group in groups.values():
        first = group[0]
        show_task = len(active) == 1 or (priority_kind == "conditions" and len(group) == 1
                                         and first["week"]["direction"] in {"rise", "fall"})
        line = _change(group, records, show_dates=not same_visits, show_task=show_task,
                       compact=compact, order=order if first is primary else "") + "。"
        if first is primary:
            line += _original_position(first, records)
        if claims is not None:
            claims.append({"role": "finding", "text": line, "series_ids": [f["series_id"] for f in group]})
        lines.append(line)
    return lead + "".join(lines), priority_kind


def week_primary_refs(f):
    """Originals behind the opening comparison, excluding context-only rows."""
    w = f["week"]
    selected = [p["id"] for p in current_points(f)]
    if not w["latest_variant"]:
        return selected
    if pair := w["pair"]:
        selected.append(pair["from_ref"])
        if level := f.get("level"):
            selected.extend(level["refs"])
            if level["before"]:
                selected.append(level["before"]["id"])
        if w["direction"] in {"rise", "fall"}:
            selected.extend(p["from_ref"] for p in w["recent"])
            if w.get("preceding"):
                selected.append(w["preceding"]["from_ref"])
            if w.get("high_ref"):
                selected.append(w["high_ref"])
    if w["stopped_ref"] and (not w["pair"] or w["barrier"] in {"conditions", "prior_work", "order"}):
        selected.extend([w["stopped_ref"], w["connected_refs"][0]])
    return list(dict.fromkeys(selected))


def week_refs(f):
    w = f["week"]
    selected = week_primary_refs(f) + w["previous_progress"]["refs"]
    selected += [w["stopped_ref"], *(r["from_ref"] for r in w["recent"])]
    return list(dict.fromkeys(ref for ref in selected if ref))


def week_details(f, records):
    w = f["week"]
    unit = outcome_unit_label(f["unit"])
    load = load_label(f["load"], f.get("load_unit"), f.get("load_basis"))
    name = f["display_exercise"]
    lines = [f"{name} · {'' if load in name else load + ' · '}原第 {f['set_position']} 组。"]
    points = current_points(f)
    when = _when(points)
    sequence = "、".join(when(p) + (f" {p['value']:g} {unit}" if p.get("value") is not None else " 未填") for p in points)
    lines.append("周内记录 " + sequence + "。")
    if len(points) == 1:
        if f.get("unconfirmed"):
            lines.append("该条条件待核对，仅列实记，不判断周内走势。")
        elif f.get("condition_split"):
            lines.append("这套条件下只有一场，不能跨条件判升降。")
        else:
            lines.append("周内只有一场，尚无周内走势。")
    elif f["in_period"]["excluded_transitions"]:
        lines.append("执行条件或先后次序受限，不能连成一条走势。")
    elif f["in_period"]["pattern"] == "fluctuating":
        lines.append("周内有升有降。")
    if w["latest_variant"]:
        lines.append(_change([f], records, order=_order(f, records)) + "。" + _original_position(f, records))
    for label, x in (("本周", w["current"]), ("上周同期", w["previous_progress"])):
        value = f"中位数 {x['median']:g} {unit}" if x["median"] is not None else "没有纳入统计的实绩"
        scope = "场纳入本段统计" if w["delta"] is None else "场可比"
        lines.append(f"{label}同组同期统计 [{x['start']}, {x['end']})，{x['sessions']} {scope}，{value}。")
    if w["delta"] is not None:
        direction = "高" if w["delta"] > 0 else "低"
        lines.append(f"本周中位数较上周同期{direction} {abs(w['delta']):g} {unit}。" if w["delta"]
                     else "本周中位数与上周同期相同。")
    elif w["previous_progress"]["observed_sessions"]:
        lines.append("同期条件或组位不连续，不能直接比较两个中位数。")
    return "".join(lines)


def _body(facts, references=None, *, named=False, claims=None):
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
                text = "练前主睡眠" + ("均为 " + _duration(left) if left == right else f" {_duration(left)}→{_duration(right)}")
                if item["support"]:
                    text += "，睡得更短与记录减少同时出现，不能确定原因"
                    priorities.add("sleep")
                elif left <= right and item["counterexamples"]:
                    text += "，这次没有睡得更短，时长缩短解释不了这次回落"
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
            # Different actions can use exactly the same two original nights.
            # Equal values alone are not evidence of a shared measurement.
            ids = tuple(tuple(side) for side in pair.get("body_refs", ()))
            key = pair["from_date"], pair["to_date"], text, ids, metric
            lines.setdefault(key, []).append(f)
            if references is not None:
                references.append({"series_id": f["series_id"], "metric": metric,
                                   "from_ref": pair["from_ref"], "to_ref": pair["to_ref"]})
    if not lines:
        late = any(p.get("late_body") for f in facts for p in current_points(f))
        subject = _names(facts) if named else ""
        return "missing", (("有记录在训练后才到达。" if late else "") + subject +
                           "缺少可比的练前身体配对，不能据此判断恢复。")
    reading = []
    for (start, end, text, _, metric), matched in lines.items():
        prefix = _names(matched) + "，" if named or len(matched) != len(facts) else ""
        if start[:4] == end[:4]:
            start, end = start[5:], end[5:]
        line = f"{prefix}{start} 和 {end}，{text}。"
        if claims is not None:
            claims.append({"role": "body", "metric": metric, "text": line,
                           "series_ids": [f["series_id"] for f in matched]})
        reading.append(line)
    if len(priorities) > 1:
        common = any(has_joint_decline(f["week"]["body"]) for f in facts)
        return ("combined" if common else "execution"), "".join(reading)
    return next(iter(priorities), "execution"), "".join(reading)


def _plan_label(plan_date):
    if not plan_date:
        return "当时选中的计划"
    day = date.fromisoformat(plan_date)
    return f"签发时所选的 {day.year} 年 {day.month} 月 {day.day} 日计划"


def _order_task(f, plan):
    w = f["week"]
    earlier = next((p for p in f["points"] if p["id"] == w["stopped_ref"]), None)
    if not earlier or w["barrier"] != "order":
        return "先核对顺序和此前完成的工作组数，只比较相同安排下的实绩"
    later = f["points"][-1]
    before, after = earlier.get("exercise_position"), later.get("exercise_position")
    if before is None or after is None or after == before:
        return "先核对实际顺序和此前完成的工作组数，原位置与新位置分开观察"
    selected = (plan.get("plan") or {}).get("position")
    text = "继续后置只与后置记录比" if after > before else "继续前移只与前移后的记录比"
    if selected in (None, before):
        unit = outcome_unit_label(f["unit"])
        day = _when([earlier, later])(earlier)
        text += f"。计划允许恢复原顺序时，另对照 {day}的 {earlier['value']:g} {unit}"
    return "先核对顺序，" + text


def _next_step(relevant, focus, plans):
    lead = relevant[0]
    if focus == "order":
        task = _order_task(lead, plans.get(lead["series_id"], {}))
        if lead["week"]["barrier"] == "prior_work":
            if lead["week"].get("prior_work_unknown"):
                return "留意做到这组之前已完成哪些工作组", "缺组开始时刻时先看两次实记，记不清无需补填。"
            return task, "此前完成的工作组数不同，执行条件一致时再对照。"
        if lead["week"]["direction"] != "fall":
            return task, "顺序一致时再看同组实绩，不能据此确定原因。"
        return task, "同顺序下再看是否回升，一次变化不能确定原因。"
    if focus == "overall":
        return ("先核对当天感受、热身和整体安排，再分别观察",
                "若只有一项回升，分开核对，不能据此确定共同原因。")
    if not lead["week"]["pair"]:
        return ("确认器械、负荷口径与组位，记下实际完成量",
                "下次有同条件记录后，再比较同一组位。")
    direction = lead["week"]["direction"]
    if direction == "rise":
        if lead["week"].get("high_ref"):
            return ("看同条件下的回升能否保持，记录实际休息",
                    "再次回落就核对执行差异，不追此前高点。")
        return ("看同条件下的增加能否保持，记录休息和努力程度",
                "持续保持后按计划核对进阶条件，单次回落分开看。")
    if direction == "level":
        question = _level_question(lead)
        if question == "below":
            return ("看同条件下是否回升，记录实际休息和动作执行",
                    "若回升，持续偏低的判断就会减弱。不必追平旧记录。")
        if question == "above":
            return ("看增加后能否保持，记录实际休息和动作执行",
                    "同条件下再回落时，先核对执行差异。")
        if question == "reserve":
            series = [f["level"]["reserve"] for f in relevant]
            change = "变化"
            if all(v == tuple(sorted(v)) for v in series):
                change = "增加"
            elif all(v == tuple(sorted(v, reverse=True)) for v in series):
                change = "减少"
            return ("一起记录自报余力和实际休息",
                    f"看余力{change}是否重复。自报不能证明实际努力相同。")
        return ("近期持平，暂无需要调整的表现依据，常规记录即可",
                "负荷、努力程度或任务改变时另作比较。")
    repeated = any(len(f["week"]["recent"]) >= 2 for f in relevant)
    update = ("同条件回升会削弱继续回落的判断。" if repeated else
              "回到原水平会削弱持续下降的判断。")
    if len(relevant) > 1:
        update += "仅一项回升就分开看。"
    if focus == "heart_rate":
        task = "核对练前感受、热身和近期安排，记录静息心率"
        update += "心率接近平常而仍回落时，心率解释会减弱。"
    elif focus == "sleep":
        task = "睡眠接近平常时，再看同条件实绩是否仍低"
        update += "睡眠接近平常而仍回落时，睡眠解释会减弱。"
    elif focus == "combined":
        task = "核对练前感受与热身，分开看睡眠和静息心率"
    elif focus == "missing":
        task = "先记一项练前疲劳感受，再看同条件实绩"
    else:
        task = "先核对实际休息和动作执行"
    if repeated:
        task += "，看能否" + ("分别" if len(relevant) > 1 else "") + "回升"
        if focus not in {"missing", "sleep", "heart_rate", "combined"}:
            task += preceding_work(relevant)
    else:
        task += "，确认回落是否重复"
    return task, update


def _plan_constraint(f, plan, focus):
    """Apply each signed restriction to its own action and work position."""
    status = plan.get("plan_status")
    if status in {"not_scheduled", "group_not_scheduled"}:
        return "未安排，不加练"
    if status == "ambiguous_instances":
        return "有重复动作，先确认实例和组位"
    if status != "conditions_changed":
        return ""
    changes = plan.get("plan_condition_changes", ())
    if focus == "order" and set(changes) == {"exercise_position"} and f["week"]["barrier"] == "order":
        # The order-specific task explicitly handles the selected position.
        return ""
    labels = {"load_value": "负荷", "load_unit": "负荷单位", "load_basis": "负荷口径",
              "exercise_position": "顺序", "equipment_instance_id": "器械", "equipment_type": "器械",
              "side": "侧别", "rom_protocol": "动作幅度"}
    fields = dict.fromkeys(labels.get(field, "执行条件") for field in changes)
    return "的" + ("、".join(fields) or "条件") + "已变，按新条件另记"


def _action_reading(relevant, changed, focus, actions, plan_date, refs):
    plans = {a["series_id"]: a for a in actions}
    subjects = {f["series_id"]: f for f in [*relevant, *changed]}
    statuses = {plans.get(s, {}).get("plan_status", "not_selected") for s in subjects}
    prefix = _plan_label(plan_date) + "中，" if statuses - {"not_selected"} else "下次有安排时，"
    constraints = defaultdict(list)
    for sid, fact in subjects.items():
        plan = plans.get(sid, {})
        if reason := _plan_constraint(fact, plan, focus):
            constraints[reason].append(fact)
        elif fact.get("descriptive_only"):
            changes = plan.get("followup_condition_changes", ())
            if plan.get("historical_additions"):
                constraints["等有新实绩再核对，签发前的训练仅作历史"].append(fact)
            elif changes and (plan.get("followup") or {}).get("history"):
                constraints["，" + next_check(plan)].append(fact)
            elif "rest_seconds" in changes:
                constraints["先记下实际休息，休息可比后再看表现"].append(fact)
            elif not (fact["week"]["direction"] == "level" and _level_question(fact) == "reserve"):
                constraints["先确认执行和休息约定，再看同条件实绩"].append(fact)
    blocked = {f["series_id"] for group in constraints.values() for f in group}
    allowed = [f for f in relevant if f["series_id"] not in blocked]
    sentences = []

    pending = {(a["exercise_id"], a["set_position"]) for a in actions
               if a.get("prior_observation") and a["status"] == "awaiting_observation"}

    def add(group, text):
        # Only one group may have been filled. Scope the recommendation to
        # its original position even when there is no second current track.
        labels = []
        for fact in group:
            name = fact.get("display_exercise") or fact["exercise"]
            slot = fact["set_position"]
            if (slot and f"第 {slot} 组" not in name
                    and any(key == fact["exercise_id"] and other != slot for key, other in pending)):
                name += f"第 {slot} 组"
            labels.append(name)
        name = "、".join(dict.fromkeys(labels))
        if _one_exercise(group):
            positions = sorted(f["set_position"] for f in group)
            name = group[0]["exercise"] + "、".join(f"第 {position} 组" for position in positions)
        line = (prefix if not sentences else "") + name + text + "。"
        ids = [f["series_id"] for f in group]
        refs["action"].extend(ids)
        refs["claims"].append({"role": "action", "text": line, "series_ids": ids})
        sentences.append(line)

    for note, group in constraints.items():
        add(group, note)
    if allowed:
        task, update = _next_step(allowed, focus, plans)
        add(allowed, "，" + task)
    else:
        update = "下次有安排且条件一致时再对照，旧成绩不作目标。"
    separate = defaultdict(list)
    for f in changed:
        if f["series_id"] not in blocked and f not in allowed:
            order = f["week"]["barrier"] in {"order", "prior_work"}
            separate["顺序与此前完成的工作组数" if order else "器械和负荷"].append(f)
    for reason, group in separate.items():
        add(group, "另核对" + reason)
    # A stable first set does not close a second set's earlier decline.
    pending_falls = defaultdict(list)
    for plan in actions:
        sid = plan["series_id"]
        old = plan.get("prior_observation") or {}
        before = (old.get("preceding_record") or {}).get("value")
        previous = (old.get("baseline") or {}).get("value")
        if (sid in subjects or plan["status"] != "awaiting_observation" or before is None
                or previous is None or before <= previous or not plan.get("set_position")
                or plan.get("plan_status") not in {"selected", "not_selected"}):
            continue
        if not plan.get("stopped_refs"):
            pending_falls[plan["set_position"]].append(plan)
    for position, group in pending_falls.items():
        names = "、".join(p["exercise"] for p in group)
        line = f"有安排时，轮到{names}第 {position} 组再看是否回升。"
        ids = [p["series_id"] for p in group]
        refs["action"].extend(ids)
        refs["claims"].append({"role": "action", "text": line, "series_ids": ids})
        sentences.append(line)
    return "".join(sentences), update


def week_brief(targets, actions, overall, facts, training, historical, body_overview, *, plan_date=None, claims=None):
    safety = "状态如常、无相关不适且热身正常才对照。有不适或明显疲劳先处理，不勉强复测。"
    refs = {"finding": [], "body": [], "action": [], "claims": claims if claims is not None else []}
    prior = handoff(actions, claims=refs["claims"])
    prior_ids = [a["series_id"] for a in actions if a.get("prior_observation")]
    if not targets:
        recorded = bool(training.get("completed_work_sets"))
        finding = ("本周已有工作组，部位归属待核对。" if recorded else
                   "本周尚无工作组实绩。缺记录不等于没训练。")
        if prior:
            finding = prior + finding
            refs["finding"] = prior_ids
        elif historical and not recorded:
            finding += "历史有" + "、".join(dict.fromkeys(historical)) + "的记录。"
        return "start", {"finding": finding, "body": body_overview or "身体记录不足，不能据此推断状态。",
                         "action": "下次有安排时，记录器械、负荷和实际完成量。未安排不加练。",
                         "safety": safety, "update": "同条件下再有实绩，才可核对变化。", "references": refs}

    finding = prior + "\n".join(dict.fromkeys(t["headline"] for t in targets))
    refs["finding"] = list(dict.fromkeys(s for t in targets for s in t["series_ids"]
                                         if facts[s]["week"]["latest_variant"]))
    refs["finding"] = list(dict.fromkeys(prior_ids + refs["finding"]))
    primary = targets[0]
    active = [facts[s] for s in primary["series_ids"] if facts[s]["week"]["latest_variant"]]
    lead = active[0]
    falling = [f for f in active if f["week"]["direction"] == "fall"]
    rising = [f for f in active if f["week"]["direction"] == "rise"]
    # Separate the lifts whose conditions need checking from the performance
    # question. A load change never erases a different lift's valid pair.
    changed = [f for f in active if not f["week"]["pair"] and f["week"]["barrier"] == "conditions"]
    level_questions = [f for f in active if _level_question(f)]
    if level_questions:
        question = _level_question(level_questions[0])
        level_questions = [f for f in level_questions if _level_question(f) == question]
    relevant = (falling or rising or level_questions or
                (active if all(f["week"]["direction"] == "level" for f in active) else [lead]))
    focus = primary["priority"]
    if overall.get("pairs") and focus not in {"conditions", "order"}:
        focus = "overall"
        shared = overall["pairs"][-1]
        relevant = [facts[s] for s in dict.fromkeys(p["series_id"] for p in shared["supports"])]
    if focus == "order":
        if lead["week"]["pair"] or not (falling or rising):
            relevant = [lead]
        else:
            changed.append(lead)
            focus = ""
    body_focus, body = _body(relevant, refs["body"], named=bool(changed) or (len(relevant) == 1 and len(active) > 1),
                             claims=refs["claims"])
    if len(targets) > 1 and body_focus != "missing" and focus != "overall":
        body = primary["label"] + "，" + body
    if not relevant[0]["week"]["pair"] and not focus:
        focus = "start"
    focus = focus or body_focus
    action, update = _action_reading(relevant, changed, focus, actions, plan_date, refs)
    if any(a.get("prior_observation") and a["status"] == "awaiting_observation" for a in actions):
        update += "未安排的组不加练。"
    return focus, dict(finding=finding, body=body, action=action, safety=safety, update=update, references=refs)
