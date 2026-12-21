"""Read one original work position at a time from the existing signed pair lists."""

from collections import defaultdict
from itertools import pairwise

from healthzip.analytics.cross_target_report import _known_protocol
from healthzip.analytics.report_observations import (
    exact_reserve,
    exposure_eligible,
    load_label,
    shared_training_edges,
    sleep_coverage,
    sleep_direction_reading,
    training_edge,
)
from healthzip.science.contracts import instant

RHR = "resting_heart_rate_bpm"


def _points(fact):
    return [p for p in fact["points"] if p["phase"] == "in_period"]


def _nights(points):
    """Use local wake dates consistently with the report-wide coverage."""
    return {s.get("date") or s["episode_id"] for p in points for s in p.get("sleep") or () if s.get("episode_id")}


def _shared_exposure(a, b):
    """The same duration alone is insufficient, even for two exercises on the same day."""
    return (
        _known_protocol(a.get("source_protocol"), require_device=True)
        and all(a.get(key) and a[key] == b.get(key) for key in (
            "source_protocol", "from_date", "to_date", "body_refs", "body_revisions"))
        and all(a["body_refs"]) and all(a["body_revisions"])
        and all(a[key] == b[key] for key in ("body_before", "body_after"))
    )


def _same_trajectory(first, other):
    if (first["exercise_id"] == other["exercise_id"] or first["set_position"] != other["set_position"]
            or first["unit"] != other["unit"]):
        return False
    a, b = first["body"]["sleep"], other["body"]["sleep"]
    if a["missing"] or b["missing"] or len(a["pairs"]) != len(b["pairs"]):
        return False
    return all(_shared_exposure(p, q) and p["outcome_before"] == q["outcome_before"]
               and p["outcome_after"] == q["outcome_after"]
               for p, q in zip(a["pairs"], b["pairs"], strict=True))


def _signals(fact, metric):
    if metric == "sleep":
        return [fact["body"]["sleep"]]
    return [s for s in fact["body"]["physiology"] if s["metric"] == metric]


def _opposite(first, candidates, metric):
    supporting = [p for s in _signals(first, metric) for p in s["support"]
                  if p["to_ref"] == first["in_period"]["latest_ref"]]
    if len(supporting) != 1:
        return None
    for other in candidates:
        if other["exercise_id"] == first["exercise_id"] or other["unit"] != first["unit"]:
            continue
        for signal in _signals(other, metric):
            contrary = signal["counterexamples"]
            if (contrary and contrary[-1]["to_ref"] == other["in_period"]["latest_ref"]
                    and contrary[-1]["outcome_after"] > contrary[-1]["outcome_before"]
                    and _shared_exposure(supporting[0], contrary[-1])):
                return other, supporting[0], contrary[-1]
    return None


def _range(pair):
    return f"{pair['body_before']:g}→{pair['body_after']:g}"


def _clock_range(pair):
    from .observation_prose import _duration

    return "→".join(_duration(pair[key]).strip() for key in ("body_before", "body_after"))


def _outcome(pair):
    return f"{pair['outcome_before']:g}→{pair['outcome_after']:g}"


def day_label(value):
    return value[5:10].replace("-", "/")


def _dates(first, last=None):
    last = last or first
    return f"{day_label(first['from_date'])}→{day_label(last['to_date'])}"


def task_label(fact):
    """Always name the actual load, including for a single task with no variants."""
    load = load_label(fact["load"], fact["load_unit"], fact["load_basis"])
    side = (fact["points"][0].get("condition") or {}).get("side")
    position = f"第 {fact['set_position']} 组" if fact["set_position"] else ""
    return " ".join(v for v in (fact["exercise"], fact.get("device_label"),
                    {"left": "左侧", "right": "右侧"}.get(side), load, position) if v)


def sleep_gaps(points):
    """Do not infer an absent night when the actual barrier is eligibility or timing."""
    missing, later = [], []
    for p in points:
        if p.get("sleep") or not exposure_eligible(p):
            continue
        night = p.get("retrospective_sleep")
        if night and night["review_eligible"]:
            later.append(day_label(p["date"]))
        elif not night and not p.get("unclassified_sleep"):
            missing.append(day_label(p["date"]))
    return (("、".join(dict.fromkeys(later)) + " 练后补入或确认，仅供回看。" if later else "")
            + ("、".join(dict.fromkeys(missing)) + " 缺少可用的练前主睡眠。" if missing else ""))


def _pair_refs(pair):
    return pair["from_ref"], pair["to_ref"]


def _instance_pair(pair, points):
    return tuple(points[ref]["session_exercise_id"] for ref in _pair_refs(pair))


def _conditions(fact, related, selected):
    """Keep each uninterrupted run of measured conditions on the selected sleep edges."""
    primary = {p["id"]: p for p in _points(fact)}
    pairs = {_instance_pair(edge, primary): edge for edge in selected}
    grouped, links = {}, []
    for other in sorted(related, key=lambda f: f["set_position"] or 0):
        if not other["set_position"] or any(fact[k] != other[k] for k in (
                "exercise_id", "load", "load_unit", "load_basis", "unit")):
            continue
        points = {p["id"]: p for p in _points(other)}
        for field in ("rir", "rest_seconds"):
            runs = []
            for edge in other["body"]["sleep"]["pairs"]:
                key = _instance_pair(edge, points)
                parent = pairs.get(key)
                if (None in key or not parent or parent["body_refs"] != edge["body_refs"]
                        or parent["body_revisions"] != edge["body_revisions"]):
                    continue
                a, b = (points[u] for u in _pair_refs(edge))
                if field == "rest_seconds":
                    method = a.get("rest_recorded_method")
                    if not method or method != b.get("rest_recorded_method"):
                        continue
                    start, stop = a.get(field), b.get(field)
                else:
                    method = "self_reported"
                    start, stop = exact_reserve(a), exact_reserve(b)
                if start is None or stop is None:
                    continue
                if not runs or runs[-1][0][-1]["id"] != a["id"]:
                    runs.append(([a], [start], method))
                runs[-1][0].append(b)
                runs[-1][1].append(stop)
            for run, values, method in runs:
                if len(set(values)) < 2:
                    continue
                scope = tuple(p["session_exercise_id"] for p in run)
                group = grouped.setdefault((field, tuple(values), method, scope), {
                    "field": field, "values": values, "method": method,
                    "dates": [r["date"] for r in run], "positions": [], "members": [],
                })
                refs = [p["id"] for p in run]
                if refs not in group["members"]:
                    group["positions"].append(other["set_position"])
                    group["members"].append(refs)
                    links.append(other["series_id"])
    return list(grouped.values()), links


def condition_reading(groups, *, sole_pair, legacy=False):
    sections = []
    for group in groups:
        label, unit = ("实际休息", "秒") if group["field"] == "rest_seconds" else ("自报余力", "次")
        positions = "、".join(str(n) for n in sorted(group["positions"]))
        values = "→".join(f"{n:g}" for n in group["values"])
        when = "这两场" if sole_pair else f"{day_label(group['dates'][0])} 至 {day_label(group['dates'][-1])}"
        if not sections or sections[-1][0] != when:
            sections.append((when, []))
        method = ""
        if not legacy and group["field"] == "rest_seconds":
            name = {"manual": "手记", "stopwatch": "秒表", "timer": "计时"}.get(group["method"], group["method"])
            method = f"，{name}"
        sections[-1][1].append(f"第 {positions} 组{label}也有变化（{values} {unit}{method}）。")
    return ("".join(when + "，" + "".join(parts) for when, parts in sections)
            + ("这些条件同时变化，不能单独判断睡眠的影响。" if sections else ""))


def _return_to_load(points, variants):
    """Only name a barrier established by the recorded immediate predecessor."""
    originals = {p["id"]: p for f in variants for p in _points(f)}
    changes = []
    for previous, back in pairwise(points):
        other = originals.get(back.get("previous_actual_ref"))
        if (not other or back.get("previous_uncertain")
                or not instant(previous["occurred_at"]) < instant(other["occurred_at"]) < instant(back["occurred_at"])
                or other.get("load") is None or back.get("load") is None or other["load"] == back["load"]
                or any(other[k] != back[k] for k in ("load_unit", "load_basis", "condition", "unit"))):
            continue
        before = load_label(other["load"], other["load_unit"], other["load_basis"])
        after = load_label(back["load"], back["load_unit"], back["load_basis"])
        changes.append(f"{day_label(back['date'])} 回到{after}，不能跨过 {day_label(other['date'])} 的{before} 直接比较。")
    return "".join(changes)


def _protocol_label(stream, streams):
    """Show enough of the frozen source, device and protocol to disambiguate streams."""
    if len(streams) < 2:
        return ""
    key = tuple(stream["source_protocol"])
    others = [tuple(s["source_protocol"]) for s in streams if s is not stream]
    size = len(key)
    for size in range(1, len(key) + 1):
        if all(other[:size] != key[:size] for other in others):
            break
    return "（" + " / ".join(str(field or "未注明") for field in key[:size]) + "）"


def _pulse(fact):
    """Describe each stream independently, then compare only shared training edges."""
    points = _points(fact)
    body = fact["body"]
    nights = body["sleep"]["pairs"]
    streams = _signals(fact, RHR)
    notes = []
    if any(o["metric"] == RHR for p in points for o in p.get("late_body", ())):
        notes.append("静息心率有记录在训练后才到达，未用于配对。")
    if not streams:
        return "".join(notes)
    protocols = {tuple(o.get("source_protocol") or ()) for p in points
                 for o in p.get("physiology", ()) if o["metric"] == RHR}
    if any(not _known_protocol(protocol) for protocol in protocols):
        notes.append("静息心率协议未确认，保留原值。")
    if len(protocols) > 1:
        notes.append("静息心率存在来源变化，分开核对。" if len({p[0] for p in protocols if p}) > 1
                     else "静息心率设备或协议不同，分开核对。")
    pulse = [p for stream in streams for p in stream["pairs"]]
    if not pulse:
        return "".join(notes) or "缺少可配对的练前静息心率。"
    shared = shared_training_edges(nights, pulse)
    joint = {training_edge(s) for s, _ in shared}
    if nights:
        notes.append(f"睡眠和静息心率共同对照 {len(shared)} 对。")
    if nights and not shared:
        if set(map(training_edge, nights)).isdisjoint(map(training_edge, pulse)):
            notes.append("两项记录来自不同训练对，无法判断是否共同变化。")
        elif len(set(map(training_edge, nights))) < len(nights):
            notes.append("同一次对照有多条睡眠来源，无法合并判断。")
        elif len(set(map(training_edge, pulse))) < len(pulse):
            notes.append("同一次对照有多条心率来源，无法合并判断。")
        else:
            notes.append("无法核对两端原组及其修订，未合并判断。")
    if shared:
        falling = [(s, p) for s, p in shared if s["outcome_after"] < s["outcome_before"]]
        shorter = [(s, p) for s, p in falling if s["body_after"] < s["body_before"]]
        rising = [p for _, p in shorter if p["body_after"] > p["body_before"]]
        if falling:
            notes.append(f"其中 {len(falling)} 对实绩回落。")
        if rising:
            notes.append(f"{len(rising)} 对同时出现睡眠缩短、静息心率升高和实绩回落。")
        if len(shorter) > len(rising):
            notes.append(f"{len(shorter)-len(rising)} 对睡眠缩短且实绩回落，静息心率未升高，线索不一致。")
        # Never construct a single range across an interruption or mixed directions.
        s, p = shared[-1]
        notes.append(f"{_dates(p)} 睡眠 {_range(s)} 分钟，静息心率 {_range(p)} bpm。")
    unit = {"repetitions": "次", "m": "米", "s": "秒"}.get(fact["unit"], fact["unit"] or "")
    for stream in streams:
        separate = [p for p in stream["pairs"] if training_edge(p) not in joint]
        if separate:
            p = separate[-1]
            source = _protocol_label(stream, streams)
            notes.append(f"单独核对静息心率{source} {len(separate)} 对，最近 {_dates(p)} "
                         f"{_range(p)} bpm，实绩 {_outcome(p)} {unit}。")
    return "".join(notes)


def _without_pair(fact, variants, original):
    points = [p for f in variants for p in _points(f)]
    sessions = len({p["session_id"] for p in points})
    nights = _nights(points)
    later = [p["retrospective_sleep"] for p in points if p.get("retrospective_sleep")]
    late = {s["date"] for s in later if s["review_eligible"]}
    if late:
        return (f"{sessions} 场中有 {len(late)} 晚主睡眠在训练后补入或确认，仅供回看。"
                "同组位可用的练前睡眠对照为 0 次。")
    if later:
        last = max(later, key=lambda s: instant(s["ended_at"]))
        if last["complete"] is not True:
            timing = {True: "训练前确认的", False: "事后确认的"}.get(last["confirmed_before_training"], "")
            return f"{timing}主睡眠片段记录到 {last['minutes']:g} 分钟，整夜时长未知，不计完整夜。"
        return "主睡眠来源或可见时刻未核实，只列原值。"
    if not nights and any(p.get("unclassified_sleep") for p in points):
        return "有睡眠片段，未确认主睡眠，不能用来核对整夜时长。"
    if not nights:
        if fact["body"]["physiology"]:
            return "缺少睡眠对照。" + (_pulse(fact) or "其他身体记录无法补齐睡眠。")
        return original
    subject = fact.get("display_exercise", fact["exercise"]) if len(variants) == 1 else fact["exercise"]
    intro = f"{subject} {sessions} 场、{len(nights)} 晚主睡眠，严格对照 0 次。"
    if fact.get("prior_work_unknown") and any(not p.get("set_started_at") for p in points):
        return intro + "缺少组开始时刻，组前完成量待核对。"
    if len({(p.get("load"), p.get("load_unit")) for p in points}) > 1:
        return intro + "换重后缺少相邻同重、同组位的重复记录。"
    reasons = {m["reason"] for m in fact["body"]["sleep"]["missing"]}
    if reasons & {"both_missing", "left_missing", "right_missing"}:
        return intro + (sleep_gaps(points) or "相邻场次未能同时取得练前主睡眠。")
    if "source_protocol_changed" in reasons:
        return intro + "睡眠来源或协议不同。"
    if "protocol_unknown" in reasons:
        return intro + "睡眠协议未确认。"
    if "ambiguous" in reasons:
        return intro + "同一时段有多条睡眠记录，不能唯一配对。"
    if "same_day" in reasons or "same_observation" in reasons:
        return intro + "同一天或同一晚的记录不能重复配对。"
    if "conditions_not_eligible" in reasons:
        return intro + "相邻训练的条件或组前完成量不一致或未确认，不能跨过中间场次配对。"
    return intro + ("同条件记录不足。" if sessions <= 1 else "请核对组位、顺序和两端记录。")


def _descriptive_span(item, unit):
    """No endpoints across gaps or reversals, even if each observed pair rose."""
    pairs = item["pairs"]
    if len(item["direction_counts"]) != 1:
        return ""
    first, last = pairs[0], pairs[-1]
    contiguous = all(a["to_ref"] == b["from_ref"] for a, b in zip(pairs, pairs[1:]))
    if not contiguous:
        first = last
    suffix = {"repetitions": "次", "s": "秒", "m": "米"}.get(unit, unit or "")
    if first["sleep_outcome_direction"] == "same_level":
        when = "配对记录均为" if contiguous else "最近一对为"
        return f"{_dates(first, last)} {when} {last['body_after']:g} 分钟、{last['outcome_after']:g} {suffix}。"
    when = "最近一对" if not contiguous else ""
    if contiguous and first["sleep_outcome_direction"] == "shorter_fall":
        when = f"{len(pairs)} 次回落期间，"
    return (f"{when}{_dates(first, last)} 睡眠 {first['body_before']:g}→{last['body_after']:g} 分钟，"
            f"实绩 {first['outcome_before']:g}→{last['outcome_after']:g} {suffix}。")


def body_highlight(moving, candidates, focus, original, *, selection):
    """Read the main task without adding evidence from unrelated dates or variants."""
    if not moving or focus == "order":
        return original, []
    first = moving[0]
    variants = [f for f in candidates if f["exercise_id"] == first["exercise_id"]
                and f["set_position"] == first["set_position"]]
    item = first["body"]["sleep"]
    points = _points(first)
    pairs = item["pairs"]
    if not pairs:
        if pulse := _opposite(first, candidates, RHR):
            other, a, b = pulse
            unit = {"repetitions": "次", "m": "米", "s": "秒"}.get(first["unit"], "")
            return (f"{_dates(a)} 同一对练前静息心率记录（{_range(a)} bpm），"
                    f"{task_label(first)} {_outcome(a)} {unit}，"
                    f"{task_label(other)}却 {_outcome(b)} {unit}，"
                    "不能把回落推广到全身。"), [first["series_id"], other["series_id"]]
        if focus == "heart_rate":
            return original, []
        if not any(p.get("sleep") or p.get("unclassified_sleep") or p.get("retrospective_sleep")
                   for p in points) and not any(p.get("late_body") or p.get("physiology") for p in points):
            if any("outcome_series_condition_or_protocol_unknown" in p.get("limitations", ()) for p in points):
                return (f"{task_label(first)} 的执行协议尚未确认，保留实绩，无法作同条件的睡眠对照。",
                        [first["series_id"]])
            if all(exposure_eligible(p) for p in points):
                dates = list(dict.fromkeys(day_label(p["date"]) for p in points))
                when = "、".join(dates) if len(dates) <= 4 else f"本月 {len(dates)} 个训练日"
                return f"{first['exercise']} {when} 都缺少可用的练前主睡眠。" + original, [first["series_id"]]
            return original, []
        if any(s["counterexamples"] for s in first["body"]["physiology"]):
            return "缺少睡眠对照。" + original, []
        # Only combine single visits across loads when none has a repeated
        # measurement. A different load may already have valid pairs.
        if any(f["in_period"]["sessions"] > 1 for f in variants):
            variants = [first]
        return _without_pair(first, variants, original), [f["series_id"] for f in variants]
    n, k = len(item["support"]), len(item["counterexamples"])
    nights = _nights(points)
    unit = {"repetitions": "次", "m": "米", "s": "秒"}.get(first["unit"], first["unit"] or "")
    outcome = {"repetitions": "次数", "m": "完成距离", "s": "完成时长"}.get(first["unit"], "实绩")
    # A shared trajectory is one run of sleep observations. Link both
    # original tasks when the joint counterexample reader describes both.
    matches = [other for other in moving if _same_trajectory(first, other)] if k and not n else []
    names = "、".join(dict.fromkeys(task_label(f) for f in [first, *matches]))
    title = f"{names}，{first['in_period']['sessions']} 场、{len(nights)} 晚。"
    count = sleep_direction_reading(item, first["unit"])
    latest = pairs[-1]
    if len(pairs) == 1:
        times = _clock_range(latest)
        title = f"{names}，本月 {first['in_period']['sessions']} 场、{len(nights)} 晚。"
        detail = (f"{_dates(latest)}，睡眠 {times}（{_range(latest)} 分钟），{_outcome(latest)} {unit}。"
                  "只对上这两次。" + _return_to_load(points, variants))
        if item["missing"]:
            detail += sleep_coverage(item, monthly_brief=True)
    elif item["coverage"]["paired_falls"] < item["coverage"]["falls"]:
        detail = sleep_coverage(item, monthly_brief=True)
    elif item["missing"] and latest["to_ref"] != first["in_period"]["latest_ref"]:
        detail = f"另有 {len(item['missing'])} 次未能配对，包括最近一次。"
    elif latest in item["counterexamples"] and latest["body_after"] < latest["body_before"]:
        if latest["outcome_after"] == latest["outcome_before"]:
            detail = (f"最近 {_dates(latest)} 睡眠缩短（{_range(latest)} 分钟），"
                      f"{outcome}仍持平在 {latest['outcome_after']:g} {unit}。")
        elif all(p in item["counterexamples"] and p["outcome_after"] > p["outcome_before"]
                 for p in pairs) and not item["missing"]:
            detail = (f"{_dates(pairs[0], latest)} 睡眠逐次缩短（{pairs[0]['body_before']:g}→"
                      f"{latest['body_after']:g} 分钟），{outcome}却增加（{pairs[0]['outcome_before']:g}→"
                      f"{latest['outcome_after']:g} {unit}）。")
        else:
            detail = (f"最近 {_dates(latest)} 睡眠缩短（{_range(latest)} 分钟），"
                      f"{outcome}反而回升（{_outcome(latest)} {unit}）。")
    elif n and k:
        contrast = next((p for p in reversed(item["counterexamples"]) if p["body_after"] > p["body_before"]), None)
        if contrast:
            detail = (f"{_dates(contrast)} 睡眠回升（{_range(contrast)} 分钟），"
                      f"{outcome}仍下降（{_outcome(contrast)} {unit}）。")
        else:
            detail = ""
    elif k:
        falls = item["coverage"]["paired_falls"]
        detail = f"{falls} 次回落都有睡眠对照。" if falls else ""
        detail += f"最近一对 {_dates(latest)}，睡眠 {_range(latest)} 分钟，{outcome} {_outcome(latest)} {unit}。"
        earlier = next((p for p in reversed(item["counterexamples"])
                        if p["body_after"] < p["body_before"] and p["outcome_after"] > p["outcome_before"]), None)
        if earlier:
            times = _clock_range(earlier)
            detail += (f"此前 {_dates(earlier)} 睡眠缩短，{times}（{_range(earlier)} 分钟），"
                       f"{outcome}反而从 {earlier['outcome_before']:g} 增至 {earlier['outcome_after']:g} {unit}。")
    else:
        detail = _descriptive_span(item, first["unit"])
    if not detail:
        detail = f"最近一对 {_dates(latest)}，睡眠 {_range(latest)} 分钟，{outcome} {_outcome(latest)} {unit}。"
    links = [f["series_id"] for f in [first, *matches]]
    # The opening includes the existing primary evidence. Other positions
    # only contribute the actual edges whose execution conditions are cited.
    contrast = _opposite(first, candidates, "sleep")
    primary = item["pairs"]
    selected = [_pair_refs(p) for p in reversed(primary)]
    selected.extend(_pair_refs(p) for f in matches for p in reversed(f["body"]["sleep"]["pairs"]))
    if contrast:
        opposite, _, _ = contrast
        other = opposite["body"]["sleep"]
        a, b = item["support"], other["counterexamples"]
        if (not item["missing"] and not other["missing"] and len(a) == len(b) == len(pairs)
                and all(_shared_exposure(p, q) and q["outcome_after"] > q["outcome_before"]
                        for p, q in zip(a, b, strict=True))):
            left = f"{a[0]['outcome_before']:g}→{a[-1]['outcome_after']:g}"
            right = f"{b[0]['outcome_before']:g}→{b[-1]['outcome_after']:g}"
            selected.extend(_pair_refs(p) for p in reversed(b))
            when = f"{_dates(a[0], a[-1])} 同一组睡眠记录逐次缩短（{a[0]['body_before']:g}→{a[-1]['body_after']:g} 分钟）"
        else:
            left, right = _outcome(a[-1]), _outcome(b[-1])
            selected.append(_pair_refs(b[-1]))
            when = f"{_dates(a[-1])} 最近同一对睡眠记录（{_range(a[-1])} 分钟）"
        detail = (f"{when}，{task_label(first)} {left} {unit}，"
                  f"{task_label(opposite)}却 {right} {unit}，不能推广到全身。")
        links.append(opposite["series_id"])
    detail += _pulse(first)
    if (item["missing"] and latest["to_ref"] == first["in_period"]["latest_ref"]
            and item["coverage"]["paired_falls"] == item["coverage"]["falls"]):
        detail += f"另有 {len(item['missing'])} 次相邻记录未能配对。"
    if item["missing"]:
        detail += sleep_gaps(points)
    groups, affected = _conditions(first, candidates, primary)
    for group in groups:
        selected.extend(edge for refs in group["members"] for edge in reversed(list(pairwise(refs))))
    selection.update(sleep_pairs=[list(pair) for pair in dict.fromkeys(selected)], conditions=groups,
                     primary_refs=[p["id"] for p in points])
    conditions = condition_reading(groups, sole_pair=len(primary) == 1)
    limitation = "" if conditions else "不能确定原因，也不能判断整体恢复。"
    return title + count + detail + conditions + limitation, links + affected


def _review_entry(night):
    if night["review_eligible"]:
        label = "训练后补入" if night["known_before_training"] is False else "事后确认"
        reading = f"{label}，仅供回看 · 主睡眠 {night['minutes']:g} 分钟"
    else:
        suffix = "整夜时长未知" if night["complete"] is not True else "来源或时序待核"
        reading = f"主睡眠片段 {night['minutes']:g} 分钟，{suffix}"
    if night["confirmed_at"]:
        timing = "训练前确认" if night["confirmed_before_training"] else "事后确认"
        reading += f" · {timing}于 {night['confirmed_at']}"
    sources = [
        "睡眠 " + night["started_at"] + " 至 " + night["ended_at"],
        "训练开始 " + night["training_started_at"],
        "本次修订可见 " + (night["available_at"] or "未知"),
        " / ".join(str(v or "未注明") for v in night.get("protocol") or ()),
        *night["record_refs"],
        *(r["revision_sha256"] for r in night["revisions"] if r.get("revision_sha256")),
    ]
    if night["confirmation_id"]:
        sources.append("主睡眠确认 " + night["confirmation_id"])
    return {**night, "reading": reading, "sources": sources, "refs": []}


def bind_body_review(graph, ordered, brief, body, evidence, facts, sources):
    """Re-use the original rows and evidence indices; never append graph points or pairs."""
    from .report_reading import number, outcome_unit_label

    entries = {}
    for p in ordered:
        if graph and p["id"] in graph["marks"]:
            notes = []
            for obs in p.get("late_body") or ():
                if obs["metric"] not in {RHR, "hrv_sdnn_ms"} or obs.get("value") is None:
                    continue
                name, unit = ("静息心率", "bpm") if obs["metric"] == RHR else ("SDNN", "ms")
                source = " / ".join(str(v or "未注明") for v in obs["source_protocol"] or ())
                notes.append(f"仅供回看 · {name} {obs['value']:g} {unit} · 观测 {obs['observed_at']} · "
                             f"训练后到达 {obs['available_at']} · {source} · {obs['record_ref']} · "
                             f"修订 {obs['revision'] or '未注明'}")
            if notes:
                graph["marks"][p["id"]]["late_observations"] = notes
        night = p.get("retrospective_sleep")
        if not night or p["phase"] != "in_period":
            continue
        key = p["session_id"], night["episode_id"]
        if key not in entries:
            entries[key] = _review_entry(night)
        item = entries[key]
        item["refs"].append(p["id"])
        if graph and p["id"] in graph["marks"]:
            graph["marks"][p["id"]]["review_night"] = {k: item[k] for k in ("reading", "sources")}
    index = {p["id"]: p for p in ordered}
    later, raw = [], []
    for item in entries.values():
        (later if item["review_eligible"] else raw).append(item)
        by_action = defaultdict(list)
        for ref in item["refs"]:
            p = index[ref]
            by_action[p["session_exercise_id"]].append(p)
        values = []
        for points in by_action.values():
            slots = "、".join(
                f"第 {p['set_position']} 组 " + (
                    f"{number(p['value'])} {outcome_unit_label(p['unit'])}" if p["value"] is not None else "未填"
                ) for p in points
            )
            values.append(f"{points[0]['exercise']} {slots}")
        body.append(f"睡眠结束日 {item['date']} · {item['reading']}。"
                    f"训练开始 {item['training_started_at']}，{'，'.join(values)}。")
    # The scope reader has its own body text for multi-area reports. Do not
    # promote a single missing-pair note over a more specific signed reason.
    if graph:
        for scope in graph["scopes"]:
            marked = [graph["marks"][ref] for r in scope["rows"] for ref in r["refs"]]
            if any(m.get("night") or m.get("review_night") for m in marked):
                scope["guide"]["sleep"] = scope.get("brief", brief)["body"]
    links = defaultdict(list)
    for i, item in enumerate(evidence):
        if item["role"] == "body" and item["metric"] == "main_sleep_minutes":
            links[item["series_id"]].append(i)
    tracks = []
    for sid, fact in facts.items():
        sleep = fact["body"]["sleep"]
        tracks.append({
            "series_id": sources.get(sid, sid), "exercise_id": fact["exercise_id"],
            "position": fact["set_position"], "sessions": fact["in_period"]["sessions"],
            "paired": len(sleep["pairs"]), "support": len(sleep["support"]),
            "direction_counts": sleep["direction_counts"],
            "counterexamples": len(sleep["counterexamples"]), "coverage": sleep["coverage"],
            "missing": sleep["missing"], "evidence": links[sid],
        })
    return {"version": "month-body-review-2", "series": tracks, "retrospective": later,
            "retrospective_nights": len({e["date"] for e in later}), "other_sleep": raw}
